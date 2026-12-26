"""Repositorio de conversaciones y mensajes, atados a (workspace, rol) por WHERE y RLS (ADR-13)."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb

from copiloto.db.pool import AsyncPool
from copiloto.db.session import scoped
from copiloto.domain.context import TenantScope
from copiloto.domain.errors import ConversationNotFoundError
from copiloto.domain.models import ConversationRecord, MessageRecord

MessageStatus = Literal["ok", "abstained", "budget_exhausted", "error"]

_CONVERSATION_COLUMNS = "id, title, created_at, updated_at"
_MESSAGE_COLUMNS = (
    "id, author, content, status, created_at, citations, abstained, trace, usage, latency_ms"
)


def _not_found(conversation_id: UUID) -> ConversationNotFoundError:
    return ConversationNotFoundError(f"Conversación {conversation_id} no encontrada.")


class ConversationRepository:
    """Una conversación de otro rol o tenant se comporta igual que una inexistente."""

    def __init__(self, api_pool: AsyncPool) -> None:
        self._pool = api_pool

    async def create(self, scope: TenantScope) -> ConversationRecord:
        """Crea una conversación vacía para el rol actual."""
        async with scoped(self._pool, scope) as conn:
            cur = await conn.execute(
                f"""
                INSERT INTO conversations (workspace_id, role_key)
                VALUES (%s, %s)
                RETURNING {_CONVERSATION_COLUMNS}
                """,
                (scope.workspace_id, scope.role),
            )
            row = await cur.fetchone()
        assert row is not None
        return ConversationRecord(*row)

    async def list_all(self, scope: TenantScope) -> list[ConversationRecord]:
        """Lista las conversaciones del rol, de la más reciente a la más antigua."""
        async with scoped(self._pool, scope) as conn:
            cur = await conn.execute(
                f"""
                SELECT {_CONVERSATION_COLUMNS}
                FROM conversations
                WHERE workspace_id = %s AND role_key = %s
                ORDER BY updated_at DESC, id
                """,
                (scope.workspace_id, scope.role),
            )
            return [ConversationRecord(*row) for row in await cur.fetchall()]

    async def delete(self, scope: TenantScope, conversation_id: UUID) -> None:
        """Borra la conversación y sus mensajes."""
        async with scoped(self._pool, scope) as conn:
            cur = await conn.execute(
                "DELETE FROM conversations WHERE id = %s AND workspace_id = %s AND role_key = %s",
                (conversation_id, scope.workspace_id, scope.role),
            )
            if cur.rowcount == 0:
                raise _not_found(conversation_id)

    async def list_messages(
        self, scope: TenantScope, conversation_id: UUID, *, last: int | None = None
    ) -> list[MessageRecord]:
        """Devuelve los mensajes en orden cronológico (o solo los `last` más recientes)."""
        async with scoped(self._pool, scope) as conn:
            cur = await conn.execute(
                "SELECT 1 FROM conversations WHERE id = %s AND workspace_id = %s AND role_key = %s",
                (conversation_id, scope.workspace_id, scope.role),
            )
            if await cur.fetchone() is None:
                raise _not_found(conversation_id)
            cur = await conn.execute(
                f"""
                SELECT {_MESSAGE_COLUMNS}
                FROM messages
                WHERE workspace_id = %s AND conversation_id = %s
                ORDER BY created_at DESC, id
                LIMIT %s
                """,
                (scope.workspace_id, conversation_id, last),
            )
            rows = await cur.fetchall()
        return [MessageRecord(*row) for row in reversed(rows)]

    async def add_user_message(
        self, scope: TenantScope, conversation_id: UUID, *, content: str, title: str
    ) -> UUID:
        """Guarda la pregunta; si es la primera, `title` pasa a ser el de la conversación."""
        async with scoped(self._pool, scope) as conn:
            cur = await conn.execute(
                """
                UPDATE conversations c
                SET updated_at = now(),
                    title = CASE
                      WHEN EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.id)
                      THEN c.title ELSE %s
                    END
                WHERE c.id = %s AND c.workspace_id = %s AND c.role_key = %s
                """,
                (title, conversation_id, scope.workspace_id, scope.role),
            )
            if cur.rowcount == 0:
                raise _not_found(conversation_id)
            cur = await conn.execute(
                """
                INSERT INTO messages (conversation_id, workspace_id, author, content)
                VALUES (%s, %s, 'user', %s)
                RETURNING id
                """,
                (conversation_id, scope.workspace_id, content),
            )
            row = await cur.fetchone()
        assert row is not None
        message_id: UUID = row[0]
        return message_id

    async def add_assistant_message(
        self,
        scope: TenantScope,
        conversation_id: UUID,
        *,
        content: str,
        status: MessageStatus,
        trace: dict[str, Any],
        usage: dict[str, int],
        latency_ms: int,
        citations: list[dict[str, Any]] | None = None,
        abstained: bool | None = None,
    ) -> UUID:
        """Guarda la respuesta (o el error) del turno y actualiza `updated_at`."""
        async with scoped(self._pool, scope) as conn:
            cur = await conn.execute(
                """
                UPDATE conversations SET updated_at = now()
                WHERE id = %s AND workspace_id = %s AND role_key = %s
                """,
                (conversation_id, scope.workspace_id, scope.role),
            )
            if cur.rowcount == 0:
                raise _not_found(conversation_id)
            cur = await conn.execute(
                """
                INSERT INTO messages (
                  conversation_id, workspace_id, author, content, citations,
                  abstained, status, trace, usage, latency_ms
                ) VALUES (%s, %s, 'assistant', %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    conversation_id,
                    scope.workspace_id,
                    content,
                    Jsonb(citations or []),
                    abstained,
                    status,
                    Jsonb(trace),
                    Jsonb(usage),
                    latency_ms,
                ),
            )
            row = await cur.fetchone()
        assert row is not None
        message_id: UUID = row[0]
        return message_id
