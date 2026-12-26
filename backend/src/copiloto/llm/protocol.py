"""Contratos Protocol para generación con tool calling y cálculo de embeddings."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable

from google.genai import types


class ToolMode(StrEnum):
    """Modo de invocación de herramientas en Gemini."""

    ANY = "ANY"
    AUTO = "AUTO"


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Conteo de tokens consumidos en una llamada o turno."""

    prompt: int = 0
    output: int = 0
    thoughts: int = 0

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            prompt=self.prompt + other.prompt,
            output=self.output + other.output,
            thoughts=self.thoughts + other.thoughts,
        )


@dataclass(frozen=True, slots=True)
class LLMResponse:
    """Respuesta normalizada del modelo preservando el Content original (thought signatures)."""

    content: types.Content
    function_calls: list[types.FunctionCall]
    text: str | None
    usage: TokenUsage
    finish_reason: str | None
    latency_ms: int
    model: str
    rate_limit_wait_s: float = 0.0  # espera acumulada en el rate limiter del cliente (traza)


@runtime_checkable
class LLMClient(Protocol):
    """Contrato para modelos de chat con function calling manual."""

    async def generate(
        self,
        *,
        system_instruction: str,
        contents: Sequence[types.Content],
        tools: Sequence[types.FunctionDeclaration],
        mode: ToolMode = ToolMode.ANY,
        allowed_function_names: Sequence[str] | None = None,
    ) -> LLMResponse: ...


@runtime_checkable
class Embedder(Protocol):
    """Contrato para cálculo de embeddings vectoriales normalizados."""

    @property
    def model_id(self) -> str: ...

    @property
    def dim(self) -> int: ...

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...
