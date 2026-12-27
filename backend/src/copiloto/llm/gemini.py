"""Cliente de chat con Gemini (function calling manual) y fábrica del cliente resiliente."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Literal

from google import genai
from google.genai import types

from copiloto.llm.errors import LLMRequestError, LLMUnavailable
from copiloto.llm.protocol import LLMClient, LLMResponse, TokenUsage, ToolMode
from copiloto.llm.rate_limit import AsyncTokenBucket
from copiloto.llm.retry import RetryEvent, RetryingLLMClient, RetryPolicy
from copiloto.settings import Settings


def map_usage(meta: types.GenerateContentResponseUsageMetadata | None) -> TokenUsage:
    """Convierte `usage_metadata` a `TokenUsage` (el SDK deja en None los conteos ausentes)."""
    if meta is None:
        return TokenUsage()
    return TokenUsage(
        prompt=meta.prompt_token_count or 0,
        output=meta.candidates_token_count or 0,
        thoughts=meta.thoughts_token_count or 0,
    )


def map_response(
    resp: types.GenerateContentResponse, *, model: str, latency_ms: int
) -> LLMResponse:
    """Normaliza la respuesta del SDK conservando el `Content` original sin copiarlo.

    Si el candidato llega sin contenido (p. ej. `MALFORMED_FUNCTION_CALL`), devuelve un `Content`
    sin partes: la API rechaza reenviarlo en el historial, así que hay que descartarlo.
    """
    if not resp.candidates:
        feedback = resp.prompt_feedback
        if feedback is not None and feedback.block_reason is not None:
            raise LLMRequestError(f"Gemini bloqueó la consulta ({feedback.block_reason.value}).")
        raise LLMUnavailable("Gemini devolvió una respuesta sin candidatos.")

    candidate = resp.candidates[0]
    content = candidate.content or types.Content(role="model", parts=[])
    parts = content.parts or []
    text = "".join(p.text for p in parts if p.text and not p.thought)

    return LLMResponse(
        content=content,
        function_calls=[p.function_call for p in parts if p.function_call is not None],
        text=text or None,
        usage=map_usage(resp.usage_metadata),
        finish_reason=candidate.finish_reason.value if candidate.finish_reason else None,
        latency_ms=latency_ms,
        model=model,
    )


class GeminiClient:
    """Implementa `LLMClient` con un único request por llamada: sin reintentos ni rate limit."""

    def __init__(
        self,
        model: str,
        api_key: str,
        thinking_budget: int,
        temperature: float,
        *,
        timeout_s: float = 60.0,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Se requiere GEMINI_API_KEY para usar GeminiClient")
        self._model = model
        self._thinking_budget = thinking_budget
        self._temperature = temperature
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=int(timeout_s * 1000)),
        )

    async def generate(
        self,
        *,
        system_instruction: str,
        contents: Sequence[types.Content],
        tools: Sequence[types.FunctionDeclaration],
        mode: ToolMode = ToolMode.ANY,
        allowed_function_names: Sequence[str] | None = None,
    ) -> LLMResponse:
        """Ejecuta un turno; los errores del SDK se propagan para que decida el retry."""
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=[types.Tool(function_declarations=list(tools))],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            tool_config=types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(
                    mode=types.FunctionCallingConfigMode(mode.value),
                    allowed_function_names=(
                        list(allowed_function_names) if allowed_function_names else None
                    ),
                )
            ),
            thinking_config=types.ThinkingConfig(thinking_budget=self._thinking_budget),
            temperature=self._temperature,
        )
        started = time.perf_counter()
        resp = await self._client.aio.models.generate_content(
            model=self._model, contents=list(contents), config=config
        )
        latency_ms = round((time.perf_counter() - started) * 1000)
        return map_response(resp, model=self._model, latency_ms=latency_ms)


def build_llm(
    settings: Settings,
    purpose: Literal["chat", "eval"],
    *,
    rate_limiter: AsyncTokenBucket | None = None,
    on_retry: Callable[[RetryEvent], Awaitable[None]] | None = None,
) -> LLMClient:
    """Compone el cliente resiliente para `GEMINI_CHAT_MODEL` o `GEMINI_EVAL_MODEL`, según el uso.

    Sin `rate_limiter` crea uno propio con `LLM_RPM`: quien construya un cliente por turno (para
    pasar su `on_retry`) debe compartir el limitador, o cada turno arrancaría con el cupo lleno.
    """
    if settings.gemini_api_key is None:
        raise LLMRequestError("Falta GEMINI_API_KEY en el entorno o .env.")

    model = settings.gemini_chat_model if purpose == "chat" else settings.gemini_eval_model
    client = GeminiClient(
        model=model,
        api_key=settings.gemini_api_key.get_secret_value(),
        thinking_budget=settings.gemini_thinking_budget,
        temperature=settings.gemini_temperature,
    )
    return RetryingLLMClient(
        client,
        RetryPolicy(),
        on_retry=on_retry,
        rate_limiter=rate_limiter or AsyncTokenBucket(settings.llm_rpm),
    )
