"""Conversaciones del rol actual (ADR-13)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from copiloto.api.deps import Context, get_conversation_repo
from copiloto.api.schemas import ConversationOut, MessageOut
from copiloto.repositories.conversations import ConversationRepository

router = APIRouter(prefix="/workspaces/{workspace_id}/conversations", tags=["conversations"])

Conversations = Annotated[ConversationRepository, Depends(get_conversation_repo)]


@router.get("")
async def list_conversations(ctx: Context, conversations: Conversations) -> list[ConversationOut]:
    """Conversaciones del rol, de la más reciente a la más antigua."""
    return [ConversationOut.model_validate(c) for c in await conversations.list_all(ctx.scope)]


@router.post("", status_code=201)
async def create_conversation(ctx: Context, conversations: Conversations) -> ConversationOut:
    """Crea una conversación vacía."""
    return ConversationOut.model_validate(await conversations.create(ctx.scope))


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    ctx: Context, conversations: Conversations, conversation_id: UUID
) -> None:
    """Borra la conversación y sus mensajes."""
    await conversations.delete(ctx.scope, conversation_id)


@router.get("/{conversation_id}/messages")
async def list_messages(
    ctx: Context, conversations: Conversations, conversation_id: UUID
) -> list[MessageOut]:
    """Historial con citas y trazas."""
    messages = await conversations.list_messages(ctx.scope, conversation_id)
    return [MessageOut.build(m) for m in messages]
