"""Turno de chat: persiste la conversación y reenvía los eventos del agente."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import aclosing
from dataclasses import asdict
from itertools import pairwise
from uuid import UUID

from copiloto.agent.events import AgentEvent, AnswerFinal, RunError, RunStarted
from copiloto.agent.prompts import PROMPT_VERSION
from copiloto.agent.runner import AgentRunner
from copiloto.agent.state import HistoryTurn, TurnState
from copiloto.agent.tools.base import ToolContext
from copiloto.aio import iter_with_idle
from copiloto.domain.context import RequestContext
from copiloto.domain.models import MessageRecord
from copiloto.repositories.chunks import ChunkRepository
from copiloto.repositories.conversations import ConversationRepository
from copiloto.repositories.documents import DocumentRepository
from copiloto.retrieval.hybrid import HybridSearcher

logger = logging.getLogger(__name__)

_TITLE_WORDS = 8
_TITLE_CHARS = 80


def make_title(question: str) -> str:
    """Título automático: las primeras 8 palabras de la pregunta."""
    words = question.split()
    title = " ".join(words[:_TITLE_WORDS])[:_TITLE_CHARS]
    return title if title == " ".join(words) else f"{title}…"


def pair_history(messages: Sequence[MessageRecord]) -> list[HistoryTurn]:
    """Une cada pregunta con su respuesta; omite los turnos cancelados o con error."""
    return [
        HistoryTurn(question=user.content, answer=reply.content)
        for user, reply in pairwise(messages)
        if user.author == "user" and reply.author == "assistant" and reply.status != "error"
    ]


class ChatService:
    """Compartido por todos los requests: el estado de cada turno vive en su `TurnState`."""

    def __init__(
        self,
        *,
        runner: AgentRunner,
        searcher: HybridSearcher,
        conversations: ConversationRepository,
        chunks: ChunkRepository,
        documents: DocumentRepository,
        history_turns: int,
        disconnect_poll_s: float = 1.0,
    ) -> None:
        self._runner = runner
        self._searcher = searcher
        self._conversations = conversations
        self._chunks = chunks
        self._documents = documents
        self._history_turns = history_turns
        self._disconnect_poll_s = disconnect_poll_s

    async def stream_reply(
        self,
        ctx: RequestContext,
        conversation_id: UUID,
        question: str,
        is_disconnected: Callable[[], Awaitable[bool]],
    ) -> AsyncGenerator[AgentEvent]:
        """Guarda la pregunta y devuelve los eventos del turno.

        Es una corrutina que devuelve el generador, y no un generador, para que una conversación
        inaccesible falle con 404 antes de abrir el stream.
        """
        # El margen cubre preguntas sin respuesta (turnos cancelados) entre las recientes.
        recent = await self._conversations.list_messages(
            ctx.scope, conversation_id, last=self._history_turns * 4
        )
        user_message_id = await self._conversations.add_user_message(
            ctx.scope, conversation_id, content=question, title=make_title(question)
        )
        return self._stream(
            ctx, conversation_id, user_message_id, question, pair_history(recent), is_disconnected
        )

    async def _stream(
        self,
        ctx: RequestContext,
        conversation_id: UUID,
        user_message_id: UUID,
        question: str,
        history: list[HistoryTurn],
        is_disconnected: Callable[[], Awaitable[bool]],
    ) -> AsyncGenerator[AgentEvent]:
        started = time.perf_counter()
        turn = TurnState()
        tool_ctx = ToolContext(
            scope=ctx.scope,
            workspace_name=ctx.workspace.name,
            searcher=self._searcher,
            chunks=self._chunks,
            documents=self._documents,
            turn=turn,
        )
        run_id = ""

        def _log(level: int, message: str, status: str) -> None:
            logger.log(
                level,
                message,
                extra={
                    "run_id": run_id,
                    "workspace_slug": ctx.workspace.slug,
                    "role": ctx.role.key,
                    "status": status,
                    "latency_ms": round((time.perf_counter() - started) * 1000),
                    "tokens": asdict(turn.usage),
                },
            )

        try:
            async with (
                aclosing(
                    self._runner.run(question=question, history=history, ctx=tool_ctx)
                ) as source,
                aclosing(iter_with_idle(source, self._disconnect_poll_s)) as events,
            ):
                async for event in events:
                    if event is None:
                        if await is_disconnected():
                            _log(logging.INFO, "Turno cancelado por el cliente", "cancelled")
                            return
                        continue
                    if isinstance(event, RunStarted):
                        run_id = event.run_id
                        event = event.model_copy(
                            update={
                                "conversation_id": conversation_id,
                                "user_message_id": user_message_id,
                            }
                        )
                    elif isinstance(event, AnswerFinal):
                        message_id = await self._save_answer(ctx, conversation_id, run_id, event)
                        event = event.model_copy(update={"message_id": message_id})
                        _log(logging.INFO, "Turno completado", event.status)
                    elif isinstance(event, RunError):
                        latency_ms = round((time.perf_counter() - started) * 1000)
                        await self._save_error(
                            ctx, conversation_id, run_id, event, turn, latency_ms
                        )
                        _log(logging.WARNING, f"Turno con error: {event.code}", "error")
                    yield event
        except (asyncio.CancelledError, GeneratorExit):
            # El servidor suele detectar el corte antes que el sondeo y cancela el stream.
            _log(logging.INFO, "Turno cancelado por el cliente", "cancelled")
            raise
        except Exception:
            # El stream ya empezó: la única forma de avisar es un evento.
            logger.exception("Falló el turno de chat", extra={"run_id": run_id})
            yield RunError(
                code="internal_error",
                message="Ocurrió un error inesperado.",
                retryable=True,
            )

    async def _save_answer(
        self, ctx: RequestContext, conversation_id: UUID, run_id: str, event: AnswerFinal
    ) -> UUID:
        data = event.model_dump(mode="json")
        return await self._conversations.add_assistant_message(
            ctx.scope,
            conversation_id,
            content=event.answer,
            status=event.status,
            citations=data["citations"],
            abstained=event.abstained,
            trace={
                "run_id": run_id,
                "model": event.model,
                "prompt_version": PROMPT_VERSION,
                "follow_up_questions": event.follow_up_questions,
                "steps": data["trace"],
            },
            usage=data["usage"],
            latency_ms=event.latency_ms,
        )

    async def _save_error(
        self,
        ctx: RequestContext,
        conversation_id: UUID,
        run_id: str,
        event: RunError,
        turn: TurnState,
        latency_ms: int,
    ) -> None:
        await self._conversations.add_assistant_message(
            ctx.scope,
            conversation_id,
            content=event.message,
            status="error",
            trace={
                "run_id": run_id,
                "prompt_version": PROMPT_VERSION,
                "error_code": event.code,
                "steps": [s.model_dump(mode="json") for s in turn.steps],
            },
            usage=asdict(turn.usage),
            latency_ms=latency_ms,
        )
