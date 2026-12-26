"""Chat por SSE."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from copiloto.api.deps import Context, get_chat_service
from copiloto.api.schemas import MessageCreate
from copiloto.api.sse import sse_response
from copiloto.services.chat import ChatService

router = APIRouter(prefix="/workspaces/{workspace_id}/conversations", tags=["chat"])


@router.post(
    "/{conversation_id}/messages",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def send_message(
    request: Request,
    ctx: Context,
    chat: Annotated[ChatService, Depends(get_chat_service)],
    conversation_id: UUID,
    body: MessageCreate,
) -> StreamingResponse:
    """Responde con los eventos del agente (§6); el stream termina siempre con `done`."""
    events = await chat.stream_reply(ctx, conversation_id, body.content, request.is_disconnected)
    return sse_response(events)
