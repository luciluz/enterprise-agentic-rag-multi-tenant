"""Codificación SSE, heartbeats y cierre del stream."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from uuid import uuid4

import pytest

from copiloto.agent.events import (
    AgentEvent,
    AnswerFinal,
    LLMRetry,
    RunError,
    RunStarted,
    StepStarted,
    ToolFinished,
    ToolStarted,
)
from copiloto.agent.state import StepTrace, ToolTrace
from copiloto.aio import iter_with_idle
from copiloto.api.sse import Done, Heartbeat, encode_sse, sse_stream
from copiloto.domain.models import SourceRef
from copiloto.llm.protocol import TokenUsage

ANSWER = "Sí: plazo de 10 días [1]\n\n- Área «Logística»\r\n- ñandú 🚚"

EVENTS: list[AgentEvent | Heartbeat | Done] = [
    RunStarted(run_id="r1", conversation_id=uuid4(), user_message_id=uuid4()),
    StepStarted(step=1),
    ToolStarted(call_id="c1", tool="search", label="Buscando…", args={"query": "año\nnuevo"}),
    ToolFinished(call_id="c1", tool="search", ok=True, summary="6 fragmentos", latency_ms=12),
    LLMRetry(attempt=1, wait_s=18.5, reason="Límite"),
    AnswerFinal(
        message_id=uuid4(),
        answer=ANSWER,
        citations=[
            SourceRef(
                marker=1,
                chunk_id=7,
                document_id=uuid4(),
                document_slug="devoluciones",
                document_title="Devoluciones",
                category="logistica",
                confidentiality="internal",
                page_start=None,
                page_end=None,
                section_title="1.1",
                snippet="10 días",
                quote=None,
                quote_verified=False,
            )
        ],
        abstained=False,
        status="ok",
        follow_up_questions=[],
        usage=TokenUsage(1, 2, 3),
        latency_ms=5,
        model="m",
        trace=[
            StepTrace(
                step=1, tools=[ToolTrace(call_id="c1", tool="t", args={}, ok=True, summary="")]
            )
        ],
    ),
    RunError(code="timeout", message="Tardó demasiado", retryable=True),
    Heartbeat(),
    Done(),
]


@pytest.mark.parametrize("event", EVENTS, ids=lambda e: e.type)
def test_encodes_one_frame_with_valid_utf8_json(event: AgentEvent | Heartbeat | Done) -> None:
    text = encode_sse(event).decode("utf-8")

    assert text.endswith("\n\n")
    event_line, data_line = text[:-2].split("\n")  # ningún salto de línea crudo en el JSON
    assert "\r" not in text
    assert event_line == f"event: {event.type}"
    assert data_line.startswith("data: ")
    assert json.loads(data_line[6:]) == event.model_dump(mode="json")


def test_non_ascii_text_is_not_escaped() -> None:
    final = next(e for e in EVENTS if isinstance(e, AnswerFinal))
    raw = encode_sse(final)
    assert "Logística» ".strip().encode() in raw
    assert json.loads(raw.decode().split("data: ", 1)[1])["answer"] == ANSWER


async def test_stream_sends_heartbeats_while_idle_and_ends_with_done() -> None:
    release = asyncio.Event()

    async def _events() -> AsyncGenerator[AgentEvent]:
        yield StepStarted(step=1)
        await release.wait()
        yield StepStarted(step=2)

    types: list[str] = []
    async for frame in sse_stream(_events(), heartbeat_s=0.01):
        types.append(frame.decode().split("\n", 1)[0].removeprefix("event: "))
        if types.count("heartbeat") == 2:
            release.set()

    assert types[:3] == ["step.started", "heartbeat", "heartbeat"]
    assert types[-2:] == ["step.started", "done"]


async def test_closing_the_stream_early_closes_the_source() -> None:
    closed = asyncio.Event()

    async def _events() -> AsyncGenerator[AgentEvent]:
        try:
            yield StepStarted(step=1)
            await asyncio.Event().wait()
        finally:
            closed.set()

    stream = sse_stream(_events(), heartbeat_s=0.01)
    await anext(stream)
    assert b"heartbeat" in await anext(stream)
    await stream.aclose()
    assert closed.is_set()


async def test_iter_with_idle_propagates_source_errors() -> None:
    async def _broken() -> AsyncGenerator[int]:
        yield 1
        raise ValueError("falla")

    items = iter_with_idle(_broken(), 1.0)
    assert await anext(items) == 1
    with pytest.raises(ValueError, match="falla"):
        await anext(items)
