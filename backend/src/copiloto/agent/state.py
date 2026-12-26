"""Estado mutable de un turno del agente y su traza."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from copiloto.domain.models import RetrievedChunk
from copiloto.llm.protocol import TokenUsage


class ToolTrace(BaseModel):
    """Registro de una llamada a herramienta (incluye las rechazadas antes de ejecutarse)."""

    call_id: str
    tool: str
    args: dict[str, Any]
    ok: bool
    error: str | None = None
    hint: str | None = None
    summary: str
    latency_ms: int = 0
    result_count: int = 0
    chunk_ids: list[int] = Field(default_factory=list)


class StepTrace(BaseModel):
    """Registro de un paso: una llamada al LLM y las herramientas que pidió."""

    step: int
    llm_latency_ms: int = 0
    usage: TokenUsage = TokenUsage()
    rate_limit_wait_s: float = 0.0
    retries: int = 0
    tools: list[ToolTrace] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class HistoryTurn:
    """Interacción previa de la conversación: pregunta y respuesta final."""

    question: str
    answer: str


@dataclass
class TurnState:
    """Evidencia, contadores y traza de un único turno."""

    retrieved: dict[int, RetrievedChunk] = field(default_factory=dict)
    seen_signatures: Counter[str] = field(default_factory=Counter)
    duplicate_count: int = 0
    repair_attempts: int = 0
    steps: list[StepTrace] = field(default_factory=list)
    usage: TokenUsage = field(default_factory=TokenUsage)

    def register(self, chunks: Iterable[RetrievedChunk]) -> None:
        """Habilita chunks como evidencia citable en este turno."""
        for chunk in chunks:
            self.retrieved.setdefault(chunk.chunk_id, chunk)
