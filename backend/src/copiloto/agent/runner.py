"""Loop agéntico manual: LLM → herramientas → LLM, con presupuesto, traza y cierre garantizado."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Callable, Sequence
from contextvars import ContextVar
from datetime import date
from uuid import uuid4

from google.genai import types

from copiloto.agent import memory
from copiloto.agent.events import (
    AgentEvent,
    AnswerFinal,
    AnswerStatus,
    LLMRetry,
    RunError,
    RunStarted,
    StepStarted,
    ToolFinished,
    ToolStarted,
)
from copiloto.agent.loop_guard import LoopGuard
from copiloto.agent.prompts import ABSTENTION_ANSWER, NO_TOOL_CALL_NUDGE, build_system_prompt
from copiloto.agent.state import HistoryTurn, StepTrace, ToolTrace
from copiloto.agent.tools.base import ToolContext, ToolResult
from copiloto.agent.tools.registry import ToolRegistry
from copiloto.agent.tools.submit_final_answer import SubmitFinalAnswerTool
from copiloto.llm.errors import LLMError, LLMQuotaExhausted, LLMRateLimited, LLMUnavailable
from copiloto.llm.protocol import LLMClient, ToolMode
from copiloto.llm.retry import RetryEvent
from copiloto.logging import run_id_var
from copiloto.settings import AgentSettings

logger = logging.getLogger(__name__)

SUBMIT = SubmitFinalAnswerTool.name

Emit = Callable[[AgentEvent], None]

# Destino de los reintentos del turno en curso. Cada turno corre en su propia tarea, así que un
# mismo LLMClient puede atender turnos concurrentes sin mezclar sus eventos.
_retry_sink: ContextVar[Callable[[RetryEvent], None] | None] = ContextVar(
    "retry_sink", default=None
)


async def forward_retry(event: RetryEvent) -> None:
    """Callback `on_retry` para `build_llm`: deriva el reintento al turno que lo originó."""
    sink = _retry_sink.get()
    if sink is not None:
        sink(event)


def _retry_reason(status_code: int) -> str:
    """Motivo breve para la UI: el mensaje original de Gemini es largo y habla de facturación."""
    if status_code == 429:
        return "Se alcanzó el límite de consultas por minuto del modelo"
    if status_code == 0:
        return "Falló la conexión con el modelo"
    return "El modelo no está disponible"


def _user_text(text: str) -> types.Content:
    return types.Content(role="user", parts=[types.Part.from_text(text=text)])


def _to_run_error(exc: Exception) -> RunError:
    """Traduce una falla a un mensaje para la UI, sin detalles internos."""
    if isinstance(exc, LLMQuotaExhausted):
        return RunError(
            code="quota_exhausted",
            message="Se agotó la cuota diaria del modelo. Probá más tarde.",
            retryable=False,
        )
    if isinstance(exc, LLMRateLimited):
        return RunError(
            code="rate_limited",
            message="El modelo está recibiendo demasiadas consultas. Probá en un minuto.",
            retryable=True,
        )
    if isinstance(exc, LLMUnavailable):
        return RunError(
            code="llm_unavailable",
            message="El modelo no está disponible en este momento. Probá de nuevo.",
            retryable=True,
        )
    if isinstance(exc, LLMError):
        return RunError(code="llm_error", message="El modelo rechazó la consulta.", retryable=False)
    return RunError(code="internal_error", message="Ocurrió un error inesperado.", retryable=True)


class AgentRunner:
    """Ejecuta turnos del agente. No guarda estado: todo lo mutable vive en `ctx.turn`."""

    def __init__(
        self,
        llm: LLMClient,
        registry: ToolRegistry,
        settings: AgentSettings,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._llm = llm
        self._registry = registry
        self._settings = settings
        self._clock = clock

    async def run(
        self, *, question: str, history: Sequence[HistoryTurn], ctx: ToolContext
    ) -> AsyncGenerator[AgentEvent, None]:
        """Emite los eventos del turno; el último es siempre `AnswerFinal` o `RunError`.

        El loop corre en una tarea aparte para emitir los reintentos en vivo y para que el timeout
        no alcance al consumidor. Cerrar el generador cancela el turno.
        """
        queue: asyncio.Queue[AgentEvent | None] = asyncio.Queue()
        task = asyncio.create_task(self._produce(question, history, ctx, queue.put_nowait))
        task.add_done_callback(lambda _: queue.put_nowait(None))
        try:
            while (event := await queue.get()) is not None:
                yield event
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _produce(
        self, question: str, history: Sequence[HistoryTurn], ctx: ToolContext, emit: Emit
    ) -> None:
        run_id = uuid4().hex
        run_id_var.set(run_id)

        def _on_retry(event: RetryEvent) -> None:
            ctx.turn.steps[-1].retries += 1
            logger.info("Reintento %s del LLM: %s", event.attempt, event.reason)
            emit(
                LLMRetry(
                    attempt=event.attempt,
                    wait_s=event.wait_s,
                    reason=_retry_reason(event.status_code),
                )
            )

        _retry_sink.set(_on_retry)
        emit(RunStarted(run_id=run_id))

        deadline = asyncio.timeout(self._settings.turn_timeout_s)
        try:
            async with deadline:
                final = await self._loop(question, history, ctx, emit)
        except TimeoutError as exc:
            if not deadline.expired():  # un timeout ajeno al presupuesto del turno
                logger.exception("El turno falló")
                emit(_to_run_error(exc))
                return
            logger.warning("El turno superó %s s", self._settings.turn_timeout_s)
            emit(
                RunError(
                    code="timeout",
                    message="La consulta tardó demasiado. Probá de nuevo.",
                    retryable=True,
                )
            )
        except Exception as exc:
            logger.exception("El turno falló")
            emit(_to_run_error(exc))
        else:
            emit(final)

    async def _loop(
        self, question: str, history: Sequence[HistoryTurn], ctx: ToolContext, emit: Emit
    ) -> AnswerFinal:
        started = self._clock()
        turn = ctx.turn
        guard = LoopGuard(turn)
        system = build_system_prompt(ctx.workspace_name, date.today())
        declarations = self._registry.declarations()
        contents = memory.render(history, max_turns=self._settings.history_turns)
        contents.append(_user_text(question))
        model = ""

        def _final(result: ToolResult | None, status: AnswerStatus) -> AnswerFinal:
            data = (result.data if result else None) or {
                "answer": ABSTENTION_ANSWER,
                "citations": [],
                "abstained": True,
                "follow_up_questions": [],
            }
            return AnswerFinal(
                **data,
                status=status,
                usage=turn.usage,
                latency_ms=self._elapsed_ms(started),
                model=model,
                trace=turn.steps,
            )

        for step in range(1, self._settings.max_steps + 1):
            emit(StepStarted(step=step))
            trace = StepTrace(step=step)
            turn.steps.append(trace)

            force_final = step == self._settings.max_steps or guard.must_finish
            response = await self._llm.generate(
                system_instruction=system,
                contents=contents,
                tools=declarations,
                mode=ToolMode.ANY,
                allowed_function_names=[SUBMIT] if force_final else None,
            )
            model = response.model
            turn.usage += response.usage
            trace.usage = response.usage
            trace.llm_latency_ms = response.latency_ms
            trace.rate_limit_wait_s = response.rate_limit_wait_s

            # El Content se reenvía tal cual para preservar las thought signatures. Si llegó sin
            # partes hay que omitirlo: la API lo rechaza.
            if response.content.parts:
                contents.append(response.content)
            if not response.function_calls:
                contents.append(_user_text(NO_TOOL_CALL_NUDGE))
                continue

            parts: list[types.Part] = []
            for index, call in enumerate(response.function_calls):
                call_id = call.id or f"s{step}c{index + 1}"
                result = self._reject_before_dispatch(
                    call, index, len(response.function_calls), guard
                )
                latency_ms = 0
                if result is None:
                    result, latency_ms = await self._execute(call, call_id, ctx, emit)
                trace.tools.append(
                    ToolTrace(
                        call_id=call_id,
                        tool=call.name or "",
                        args=dict(call.args or {}),
                        ok=result.ok,
                        error=result.error,
                        hint=result.hint,
                        summary=result.summary,
                        latency_ms=latency_ms,
                        result_count=result.result_count,
                        chunk_ids=result.chunk_ids,
                    )
                )
                if call.name == SUBMIT and result.ok:
                    abstained = bool((result.data or {}).get("abstained"))
                    return _final(result, "abstained" if abstained else "ok")
                parts.append(
                    types.Part.from_function_response(
                        name=call.name or "", response=result.for_llm(), id=call.id
                    )
                )
            contents.append(types.Content(role="user", parts=parts))

        return _final(None, "budget_exhausted")

    def _reject_before_dispatch(
        self, call: types.FunctionCall, index: int, total: int, guard: LoopGuard
    ) -> ToolResult | None:
        """Rechaza sin ejecutar; toda llamada recibe respuesta porque la API exige una por call."""
        if call.name == SUBMIT:
            # Fuera del loop guard: reenviar la misma respuesta inválida consume la reparación.
            if total == 1:
                return None
            return ToolResult(
                ok=False,
                error="submit_alone",
                hint="Llamá a submit_final_answer sola, después de ver los resultados.",
                summary="La respuesta final debe ir sola",
            )
        if index >= self._settings.max_calls_per_step:
            return ToolResult(
                ok=False,
                error="too_many_calls",
                hint=f"Máximo {self._settings.max_calls_per_step} llamadas por paso; "
                "repetila en el siguiente si hace falta.",
                summary="Límite de llamadas por paso",
            )
        if guard.is_duplicate(call):
            return ToolResult(
                ok=False,
                error="duplicate_call",
                hint="Ya ejecutaste esta llamada; reformulá la búsqueda o respondé.",
                summary="Llamada repetida",
            )
        return None

    async def _execute(
        self, call: types.FunctionCall, call_id: str, ctx: ToolContext, emit: Emit
    ) -> tuple[ToolResult, int]:
        name = call.name or ""
        emit(
            ToolStarted(
                call_id=call_id,
                tool=name,
                label=self._registry.status_label(call),
                args=dict(call.args or {}),
            )
        )
        started = self._clock()
        result = await self._registry.dispatch(call, ctx)
        latency_ms = self._elapsed_ms(started)
        emit(
            ToolFinished(
                call_id=call_id,
                tool=name,
                ok=result.ok,
                summary=result.summary,
                latency_ms=latency_ms,
                error=result.error,
            )
        )
        return result, latency_ms

    def _elapsed_ms(self, started: float) -> int:
        return round((self._clock() - started) * 1000)
