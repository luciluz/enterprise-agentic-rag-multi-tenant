"""Eventos que emite el agente durante un turno (unión discriminada por `type`, §6)."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from copiloto.agent.state import StepTrace
from copiloto.domain.models import SourceRef
from copiloto.llm.protocol import TokenUsage

AnswerStatus = Literal["ok", "abstained", "budget_exhausted"]


class RunStarted(BaseModel):
    """Comienzo del turno."""

    type: Literal["run.started"] = "run.started"
    run_id: str
    # Los completa ChatService: el runner no conoce la conversación.
    conversation_id: UUID | None = None
    user_message_id: UUID | None = None


class StepStarted(BaseModel):
    """Comienzo de un paso (una llamada al LLM)."""

    type: Literal["step.started"] = "step.started"
    step: int


class ToolStarted(BaseModel):
    """Comienzo de la ejecución de una herramienta."""

    type: Literal["tool.started"] = "tool.started"
    call_id: str
    tool: str
    label: str
    args: dict[str, Any]


class ToolFinished(BaseModel):
    """Resultado de una herramienta."""

    type: Literal["tool.finished"] = "tool.finished"
    call_id: str
    tool: str
    ok: bool
    summary: str
    latency_ms: int
    error: str | None = None


class LLMRetry(BaseModel):
    """El LLM falló de forma transitoria y se reintentará tras `wait_s`."""

    type: Literal["llm.retry"] = "llm.retry"
    attempt: int
    wait_s: float
    reason: str


class AnswerFinal(BaseModel):
    """Respuesta final validada, con sus fuentes hidratadas desde la DB."""

    type: Literal["answer.final"] = "answer.final"
    message_id: UUID | None = None  # lo completa ChatService al persistir la respuesta
    answer: str
    citations: list[SourceRef]
    abstained: bool
    status: AnswerStatus
    follow_up_questions: list[str]
    usage: TokenUsage
    latency_ms: int
    model: str
    trace: list[StepTrace]


class RunError(BaseModel):
    """El turno terminó sin respuesta."""

    type: Literal["run.error"] = "run.error"
    code: str
    message: str
    retryable: bool


AgentEvent = Annotated[
    RunStarted | StepStarted | ToolStarted | ToolFinished | LLMRetry | AnswerFinal | RunError,
    Field(discriminator="type"),
]
