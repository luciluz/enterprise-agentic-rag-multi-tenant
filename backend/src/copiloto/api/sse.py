"""Codificación Server-Sent Events de los eventos del agente (§6)."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Literal

from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from copiloto.agent.events import AgentEvent
from copiloto.aio import iter_with_idle

HEARTBEAT_S = 15.0


class Heartbeat(BaseModel):
    """Mantiene viva la conexión mientras el agente trabaja o espera cupo."""

    type: Literal["heartbeat"] = "heartbeat"


class Done(BaseModel):
    """Último evento de todo stream que no se cortó."""

    type: Literal["done"] = "done"


def encode_sse(event: AgentEvent | Heartbeat | Done) -> bytes:
    """Serializa un evento; el JSON no contiene saltos de línea, así que alcanza un `data:`."""
    return f"event: {event.type}\ndata: {event.model_dump_json()}\n\n".encode()


async def sse_stream(
    events: AsyncGenerator[AgentEvent], heartbeat_s: float = HEARTBEAT_S
) -> AsyncGenerator[bytes]:
    """Codifica los eventos, intercala heartbeats en los silencios y cierra con `done`."""
    async with (
        aclosing(events) as source,
        aclosing(iter_with_idle(source, heartbeat_s)) as items,
    ):
        async for item in items:
            yield encode_sse(Heartbeat() if item is None else item)
    yield encode_sse(Done())


def sse_response(events: AsyncGenerator[AgentEvent]) -> StreamingResponse:
    """Respuesta SSE sin cache ni buffering de proxies."""
    return StreamingResponse(
        sse_stream(events),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
