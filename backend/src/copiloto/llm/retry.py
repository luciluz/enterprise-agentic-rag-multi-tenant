"""Política de reintentos con backoff exponencial, jitter y lectura de RetryInfo de Gemini.

`execute_with_retry` es la base común: la usan `RetryingLLMClient` (chat) y `GeminiEmbedder`.
"""

from __future__ import annotations

import asyncio
import random
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

import httpx2
from google.genai import errors as genai_errors
from google.genai import types

from copiloto.llm.errors import (
    LLMQuotaExhausted,
    LLMRateLimited,
    LLMRequestError,
    LLMUnavailable,
)
from copiloto.llm.protocol import LLMClient, LLMResponse, ToolMode
from copiloto.llm.rate_limit import AsyncTokenBucket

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
    """Evento emitido antes de esperar un reintento (`status_code=0`: falla de red)."""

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


def _describe(err: genai_errors.APIError | httpx2.TransportError) -> str:
    """Motivo breve y apto para la UI: sin el JSON crudo de `details`."""
    if isinstance(err, genai_errors.APIError):
        return err.message or err.status or f"HTTP {err.code}"
    return f"Falla de red ({type(err).__name__})"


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
        except (genai_errors.APIError, httpx2.TransportError) as err:
            reason = _describe(err)
            code = 0
            retry_after_s: float | None = None

            if isinstance(err, genai_errors.APIError):
                code = int(err.code or 0)
                hint = parse_retry_info(err)
                retry_after_s = hint.retry_after_s

                if code == 429 and hint.is_daily_quota:
                    raise LLMQuotaExhausted(
                        "Se agotó la cuota diaria del Free Tier de Gemini. "
                        "Probá más tarde o cambiá de modelo."
                    ) from err

                if code not in policy.retry_on:
                    if code >= 500:
                        raise LLMUnavailable(
                            f"Servicio Gemini no disponible ({code}): {reason}"
                        ) from err
                    raise LLMRequestError(
                        f"Error no reintentable de Gemini ({code}): {reason}"
                    ) from err

            is_last_attempt = attempt + 1 >= policy.max_attempts
            base_backoff = min(policy.max_delay_s, policy.base_delay_s * (2**attempt))
            delay = max(retry_after_s or 0.0, base_backoff)
            delay += generator.uniform(0.0, 0.25 * delay)

            if is_last_attempt or (total_waited + delay) > policy.max_total_wait_s:
                if code == 429:
                    raise LLMRateLimited(
                        f"Límite de tasa de Gemini excedido tras {attempt + 1} intentos."
                    ) from err
                raise LLMUnavailable(
                    f"Servicio Gemini no disponible tras {attempt + 1} intentos: {reason}"
                ) from err

            if on_retry is not None:
                await on_retry(
                    RetryEvent(attempt=attempt + 1, wait_s=delay, status_code=code, reason=reason)
                )

            await sleep(delay)
            total_waited += delay

    raise LLMUnavailable("Se agotaron los reintentos configurados.")


class RetryingLLMClient:
    """Decorador de `LLMClient` que suma rate limiting y reintentos a cada request."""

    def __init__(
        self,
        inner: LLMClient,
        policy: RetryPolicy,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: random.Random | None = None,
        on_retry: Callable[[RetryEvent], Awaitable[None]] | None = None,
        rate_limiter: AsyncTokenBucket | None = None,
    ) -> None:
        self._inner = inner
        self._policy = policy
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._on_retry = on_retry
        self._rate_limiter = rate_limiter

    async def generate(
        self,
        *,
        system_instruction: str,
        contents: Sequence[types.Content],
        tools: Sequence[types.FunctionDeclaration],
        mode: ToolMode = ToolMode.ANY,
        allowed_function_names: Sequence[str] | None = None,
    ) -> LLMResponse:
        """Delega en el cliente interno; cada intento consume un token del rate limiter."""
        limiter_wait_s = 0.0

        async def _attempt() -> LLMResponse:
            nonlocal limiter_wait_s
            if self._rate_limiter is not None:
                limiter_wait_s += await self._rate_limiter.acquire()
            return await self._inner.generate(
                system_instruction=system_instruction,
                contents=contents,
                tools=tools,
                mode=mode,
                allowed_function_names=allowed_function_names,
            )

        response = await execute_with_retry(
            _attempt, self._policy, sleep=self._sleep, rng=self._rng, on_retry=self._on_retry
        )
        return replace(response, rate_limit_wait_s=limiter_wait_s)
