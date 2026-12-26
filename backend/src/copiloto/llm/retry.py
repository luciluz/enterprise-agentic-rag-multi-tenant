"""Política de reintentos con backoff exponencial, jitter y lectura de RetryInfo de Gemini.

Nota: provee la base para GeminiEmbedder; en la Fase 5 se completa con RetryingLLMClient.
"""

from __future__ import annotations

import asyncio
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from google.genai import errors as genai_errors

from copiloto.llm.errors import (
    LLMQuotaExhausted,
    LLMRateLimited,
    LLMRequestError,
    LLMUnavailable,
)

_DURATION_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*s\s*$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Configuración de reintentos ante errores transitorios (429/5xx)."""

    max_attempts: int = 5
    base_delay_s: float = 2.0
    max_delay_s: float = 60.0
    max_total_wait_s: float = 120.0
    retry_on: frozenset[int] = frozenset({429, 500, 503, 504})


@dataclass(frozen=True, slots=True)
class RetryHint:
    """Metadatos extraídos de google.rpc.RetryInfo y QuotaFailure."""

    retry_after_s: float | None
    is_daily_quota: bool


@dataclass(frozen=True, slots=True)
class RetryEvent:
    """Evento emitido antes de esperar un reintento."""

    attempt: int
    wait_s: float
    status_code: int
    reason: str


def _parse_duration_seconds(raw: Any) -> float | None:
    if isinstance(raw, int | float):
        return float(raw) if raw >= 0 else None
    if isinstance(raw, str):
        m = _DURATION_RE.match(raw)
        if m:
            return float(m.group(1))
    return None


def _extract_details_list(details: Any) -> list[dict[str, Any]]:
    """Normaliza las posibles formas de APIError.details según la versión del SDK."""
    if isinstance(details, list):
        return [d for d in details if isinstance(d, dict)]
    if isinstance(details, dict):
        error_obj = details.get("error")
        if isinstance(error_obj, dict) and isinstance(error_obj.get("details"), list):
            return [d for d in error_obj["details"] if isinstance(d, dict)]
        if isinstance(details.get("details"), list):
            return [d for d in details["details"] if isinstance(d, dict)]
        return [details]
    return []


def parse_retry_info(err: genai_errors.APIError) -> RetryHint:
    """Inspecciona APIError.details buscando retryDelay y fallos de cuota diaria (PerDay)."""
    retry_after_s: float | None = None
    is_daily_quota = False

    for item in _extract_details_list(getattr(err, "details", None)):
        raw_delay = item.get("retryDelay")
        if raw_delay is not None and retry_after_s is None:
            retry_after_s = _parse_duration_seconds(raw_delay)

        violations = item.get("violations")
        if isinstance(violations, list):
            for violation in violations:
                if isinstance(violation, dict):
                    quota_id = str(violation.get("quotaId", ""))
                    quota_metric = str(violation.get("quotaMetric", ""))
                    if "perday" in quota_id.lower() or "per_day" in quota_id.lower():
                        is_daily_quota = True
                    if "perday" in quota_metric.lower() or "per_day" in quota_metric.lower():
                        is_daily_quota = True

    msg = str(err)
    if "perday" in msg.lower() or "per_day" in msg.lower():
        is_daily_quota = True

    return RetryHint(retry_after_s=retry_after_s, is_daily_quota=is_daily_quota)


async def execute_with_retry[T](
    operation: Callable[[], Awaitable[T]],
    policy: RetryPolicy,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rng: random.Random | None = None,
    on_retry: Callable[[RetryEvent], Awaitable[None]] | None = None,
) -> T:
    """Ejecuta una corrutina aplicando backoff exponencial + jitter y respetando retryDelay."""
    generator = rng or random.Random()
    total_waited = 0.0

    for attempt in range(policy.max_attempts):
        try:
            return await operation()
        except genai_errors.APIError as err:
            code = int(getattr(err, "code", 0) or 0)
            hint = parse_retry_info(err)

            if hint.is_daily_quota:
                raise LLMQuotaExhausted(
                    "Se agotó la cuota diaria del Free Tier de Gemini. "
                    "Probá más tarde o cambiá de modelo."
                ) from err

            if code not in policy.retry_on:
                raise LLMRequestError(f"Error no reintentable de Gemini ({code}): {err}") from err

            is_last_attempt = attempt + 1 >= policy.max_attempts
            base_backoff = min(policy.max_delay_s, policy.base_delay_s * (2**attempt))
            delay = max(hint.retry_after_s or 0.0, base_backoff)
            delay += generator.uniform(0.0, 0.25 * delay)

            if is_last_attempt or (total_waited + delay) > policy.max_total_wait_s:
                if code == 429:
                    raise LLMRateLimited(
                        f"Límite de tasa de Gemini excedido tras {attempt + 1} intentos."
                    ) from err
                raise LLMUnavailable(
                    f"Servicio Gemini no disponible ({code}) tras {attempt + 1} intentos."
                ) from err

            if on_retry is not None:
                await on_retry(
                    RetryEvent(
                        attempt=attempt + 1,
                        wait_s=delay,
                        status_code=code,
                        reason=str(err),
                    )
                )

            await sleep(delay)
            total_waited += delay

    raise LLMUnavailable("Se agotaron los reintentos configurados.")
