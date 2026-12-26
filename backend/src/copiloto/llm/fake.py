"""`LLMClient` determinista y guionado para tests offline."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from google.genai import errors as genai_errors
from google.genai import types

from copiloto.llm.protocol import LLMResponse, TokenUsage, ToolMode

FAKE_MODEL = "fake-llm"

Responder = Callable[[Sequence[types.Content]], LLMResponse]


@dataclass(frozen=True, slots=True)
class ScriptedTurn:
    """Un turno del guion: devuelve `response` o lanza `error`."""

    response: LLMResponse | None = None
    error: genai_errors.APIError | None = None

    def __post_init__(self) -> None:
        if (self.response is None) == (self.error is None):
            raise ValueError("ScriptedTurn requiere exactamente uno: response o error")


@dataclass(frozen=True, slots=True)
class RecordedCall:
    """Foto de un request recibido (los `Content` son los mismos objetos, no copias)."""

    system_instruction: str
    contents: tuple[types.Content, ...]
    tools: tuple[types.FunctionDeclaration, ...]
    mode: ToolMode
    allowed_function_names: tuple[str, ...] | None


def _turn_from_parts(parts: list[types.Part]) -> ScriptedTurn:
    return ScriptedTurn(
        response=LLMResponse(
            content=types.Content(role="model", parts=parts),
            function_calls=[p.function_call for p in parts if p.function_call is not None],
            text="".join(p.text for p in parts if p.text) or None,
            usage=TokenUsage(prompt=10, output=5),
            finish_reason="STOP",
            latency_ms=0,
            model=FAKE_MODEL,
        )
    )


class FakeLLM:
    """Reproduce un guion en orden y registra cada request en `calls`."""

    def __init__(self, script: Sequence[ScriptedTurn | Responder]) -> None:
        self._script = list(script)
        self.calls: list[RecordedCall] = []

    async def generate(
        self,
        *,
        system_instruction: str,
        contents: Sequence[types.Content],
        tools: Sequence[types.FunctionDeclaration],
        mode: ToolMode = ToolMode.ANY,
        allowed_function_names: Sequence[str] | None = None,
    ) -> LLMResponse:
        """Devuelve (o lanza) el siguiente turno del guion."""
        self.calls.append(
            RecordedCall(
                system_instruction=system_instruction,
                contents=tuple(contents),
                tools=tuple(tools),
                mode=mode,
                allowed_function_names=(
                    tuple(allowed_function_names) if allowed_function_names is not None else None
                ),
            )
        )
        index = len(self.calls) - 1
        if index >= len(self._script):
            raise AssertionError(
                f"FakeLLM recibió el request {index + 1}, pero el guion tiene {len(self._script)}"
            )

        turn = self._script[index]
        if not isinstance(turn, ScriptedTurn):
            return turn(contents)
        if turn.error is not None:
            raise turn.error
        assert turn.response is not None
        return turn.response

    @staticmethod
    def call(name: str, /, **args: Any) -> ScriptedTurn:
        """Turno con una única llamada a herramienta."""
        return FakeLLM.parallel((name, args))

    @staticmethod
    def parallel(*calls: tuple[str, dict[str, Any]]) -> ScriptedTurn:
        """Turno con varias llamadas a herramientas en el mismo `Content`."""
        return _turn_from_parts(
            [types.Part.from_function_call(name=name, args=args) for name, args in calls]
        )

    @staticmethod
    def text(text: str) -> ScriptedTurn:
        """Turno de texto plano, sin llamadas a herramientas."""
        return _turn_from_parts([types.Part.from_text(text=text)])

    @staticmethod
    def error(code: int, *, retry_delay: str | None = None, daily: bool = False) -> ScriptedTurn:
        """Turno que lanza un `APIError` con la misma forma que devuelve Gemini."""
        details: list[dict[str, Any]] = []
        if code == 429:
            window = "PerDay" if daily else "PerMinute"
            details.append(
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [
                        {"quotaId": f"GenerateRequests{window}PerProjectPerModel-FreeTier"}
                    ],
                }
            )
        if retry_delay is not None:
            details.append(
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry_delay}
            )
        payload = {
            "error": {
                "code": code,
                "message": f"Error simulado {code}",
                "status": "RESOURCE_EXHAUSTED" if code == 429 else "SIMULATED",
                "details": details,
            }
        }
        error_cls = genai_errors.ServerError if code >= 500 else genai_errors.ClientError
        return ScriptedTurn(error=error_cls(code, payload))
