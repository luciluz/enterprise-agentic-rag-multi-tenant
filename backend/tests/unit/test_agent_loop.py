"""Tests del loop agéntico con `FakeLLM` y dependencias en memoria."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Sequence
from typing import Any

import pytest
from agent_fakes import FakeSearcher, make_chunk, make_context
from google.genai import types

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
from copiloto.agent.prompts import ABSTENTION_ANSWER
from copiloto.agent.runner import AgentRunner, forward_retry
from copiloto.agent.state import HistoryTurn
from copiloto.agent.tools.base import ToolContext
from copiloto.agent.tools.registry import ToolRegistry
from copiloto.llm.fake import FakeLLM, Responder, ScriptedTurn
from copiloto.llm.protocol import LLMClient, LLMResponse, TokenUsage
from copiloto.llm.rate_limit import AsyncTokenBucket
from copiloto.llm.retry import RetryingLLMClient, RetryPolicy
from copiloto.settings import AgentSettings

SEARCH = "search_knowledge_base"
CONTEXT = "get_document_context"
SUBMIT = "submit_final_answer"


def submit(*chunk_ids: int, answer: str | None = None, abstained: bool = False) -> ScriptedTurn:
    text = answer or "Son 10 días" + "".join(f" [{i}]" for i in range(1, len(chunk_ids) + 1))
    return FakeLLM.call(
        SUBMIT,
        answer=text,
        citations=[{"marker": n, "chunk_id": c} for n, c in enumerate(chunk_ids, start=1)],
        abstained=abstained,
    )


async def collect(
    llm: LLMClient,
    ctx: ToolContext,
    *,
    settings: AgentSettings | None = None,
    history: Sequence[HistoryTurn] = (),
) -> list[AgentEvent]:
    runner = AgentRunner(llm, ToolRegistry.default(), settings or AgentSettings())
    return [e async for e in runner.run(question="¿Plazo?", history=history, ctx=ctx)]


async def run_script(
    script: Sequence[ScriptedTurn | Responder],
    ctx: ToolContext | None = None,
    **kwargs: Any,
) -> tuple[FakeLLM, ToolContext, list[AgentEvent]]:
    llm = FakeLLM(script)
    ctx = ctx or make_context([make_chunk(1), make_chunk(2)])
    return llm, ctx, await collect(llm, ctx, **kwargs)


def final_of(events: list[AgentEvent]) -> AnswerFinal:
    assert isinstance(events[-1], AnswerFinal), events[-1]
    return events[-1]


def responses_in(llm: FakeLLM, request: int) -> list[types.FunctionResponse]:
    """`FunctionResponse` enviadas al final del request indicado."""
    parts = llm.calls[request].contents[-1].parts or []
    return [p.function_response for p in parts if p.function_response is not None]


def payload(response: types.FunctionResponse) -> dict[str, Any]:
    assert response.response is not None
    return response.response


async def test_happy_path_emits_events_and_hydrated_citations() -> None:
    llm, _, events = await run_script([FakeLLM.call(SEARCH, query="plazo"), submit(2)])

    assert [type(e) for e in events] == [
        RunStarted,
        StepStarted,
        ToolStarted,
        ToolFinished,
        StepStarted,
        ToolStarted,
        ToolFinished,
        AnswerFinal,
    ]
    final = final_of(events)
    assert (final.status, final.abstained, final.answer) == ("ok", False, "Son 10 días [1]")
    assert [(c.marker, c.chunk_id, c.document_slug) for c in final.citations] == [
        (1, 2, "devoluciones")
    ]
    assert final.usage == TokenUsage(prompt=20, output=10)
    assert [t.chunk_ids for s in final.trace for t in s.tools] == [[1, 2], [2]]
    assert len(llm.calls) == 2
    assert "Empresa Demo" in llm.calls[0].system_instruction


async def test_model_content_is_resent_as_same_object() -> None:
    first = FakeLLM.call(SEARCH, query="plazo")
    llm, _, _ = await run_script([first, submit(1)])

    assert first.response is not None
    assert llm.calls[1].contents[-2] is first.response.content


async def test_parallel_calls_are_answered_in_order_with_name_and_id() -> None:
    turn = FakeLLM.parallel((SEARCH, {"query": "plazo"}), (CONTEXT, {"chunk_id": 1}))
    assert turn.response is not None
    turn.response.function_calls[0].id = "abc"

    llm, _, events = await run_script([turn, submit(1)])

    assert llm.calls[1].contents[-1].role == "user"
    assert [(r.name, r.id) for r in responses_in(llm, 1)] == [(SEARCH, "abc"), (CONTEXT, None)]
    assert [e.call_id for e in events if isinstance(e, ToolStarted)][:2] == ["abc", "s1c2"]


@pytest.mark.parametrize(
    "args", [{"query": "x"}, {}, {"query": "plazo", "workspace_id": "otro"}, {"query": 7}]
)
async def test_invalid_or_extra_args_are_rejected_and_loop_continues(args: dict[str, Any]) -> None:
    searcher = FakeSearcher([make_chunk(1)])
    ctx = make_context([make_chunk(1)], searcher=searcher)
    llm, _, events = await run_script(
        [ScriptedTurn(response=FakeLLM.parallel((SEARCH, args)).response), submit(abstained=True)],
        ctx,
    )

    [response] = responses_in(llm, 1)
    assert payload(response)["error"] == "invalid_arguments"
    assert payload(response)["hint"]
    assert searcher.queries == []
    assert final_of(events).status == "abstained"


async def test_unknown_tool_is_rejected() -> None:
    llm, _, _ = await run_script([FakeLLM.call("drop_tables"), submit(abstained=True)])
    assert payload(responses_in(llm, 1)[0])["error"] == "invalid_arguments"


async def test_last_step_forces_submit_and_budget_exhaustion_abstains() -> None:
    script = [FakeLLM.call(SEARCH, query=f"consulta {i}") for i in range(3)]
    llm, _, events = await run_script(script, settings=AgentSettings(max_steps=3))

    assert [c.allowed_function_names for c in llm.calls] == [None, None, (SUBMIT,)]
    final = final_of(events)
    assert (final.status, final.abstained, final.citations) == ("budget_exhausted", True, [])
    assert final.answer == ABSTENTION_ANSWER


async def test_two_duplicates_force_final_step() -> None:
    llm, ctx, events = await run_script(
        [
            FakeLLM.call(SEARCH, query="Crédito  B"),
            FakeLLM.call(SEARCH, query="credito b"),
            FakeLLM.call(SEARCH, query="CRÉDITO B"),
            submit(1),
        ]
    )

    assert payload(responses_in(llm, 2)[0])["error"] == "duplicate_call"
    assert [c.allowed_function_names for c in llm.calls] == [None, None, None, (SUBMIT,)]
    assert ctx.turn.duplicate_count == 2
    assert final_of(events).status == "ok"


async def test_submit_mixed_with_other_tools_is_rejected() -> None:
    mixed = FakeLLM.parallel(
        (SEARCH, {"query": "plazo"}), (SUBMIT, {"answer": "x", "abstained": True})
    )
    llm, _, events = await run_script([mixed, submit(1)])

    found, rejected = responses_in(llm, 1)
    assert payload(found)["ok"] is True
    assert payload(rejected)["error"] == "submit_alone"
    assert final_of(events).status == "ok"


async def test_calls_over_the_limit_are_answered_without_running() -> None:
    searcher = FakeSearcher([make_chunk(1)])
    ctx = make_context([make_chunk(1)], searcher=searcher)
    calls = [(SEARCH, {"query": f"consulta {i}"}) for i in range(3)]
    llm, _, _ = await run_script(
        [FakeLLM.parallel(*calls), submit(1)], ctx, settings=AgentSettings(max_calls_per_step=2)
    )

    assert [payload(r).get("error") for r in responses_in(llm, 1)] == [None, None, "too_many_calls"]
    assert len(searcher.queries) == 2


async def test_tool_exception_becomes_internal_error_without_leaking_detail() -> None:
    searcher = FakeSearcher([], error=RuntimeError("password=secreto"))
    llm, _, events = await run_script(
        [FakeLLM.call(SEARCH, query="plazo"), submit(abstained=True)],
        make_context(searcher=searcher),
    )

    response = payload(responses_in(llm, 1)[0])
    assert response["error"] == "internal_error"
    assert "secreto" not in str(response)
    assert "secreto" not in "".join(e.model_dump_json() for e in events)
    assert final_of(events).status == "abstained"


async def test_invalid_citation_is_repaired_once() -> None:
    llm, ctx, events = await run_script(
        [FakeLLM.call(SEARCH, query="plazo"), submit(99), submit(1)]
    )

    rejected = payload(responses_in(llm, 2)[0])
    assert rejected["error"] == "invalid_citations"
    assert "99" in rejected["hint"]
    assert "[1, 2]" in rejected["hint"]
    assert ctx.turn.repair_attempts == 1
    assert final_of(events).status == "ok"


async def test_second_invalid_citation_abstains_even_if_identical() -> None:
    _, _, events = await run_script(
        [FakeLLM.call(SEARCH, query="plazo"), submit(99, answer="Dato falso [1]"), submit(99)]
    )

    final = final_of(events)
    assert (final.status, final.answer) == ("abstained", ABSTENTION_ANSWER)
    assert final.citations == []


async def test_citation_is_dropped_if_permissions_change_during_turn() -> None:
    chunks = [make_chunk(1), make_chunk(2, slug="revocado")]
    ctx = make_context(chunks, visible=[chunks[0]])
    _, _, events = await run_script(
        [FakeLLM.call(SEARCH, query="plazo"), submit(2, 1, answer="A [1]. B [2].")], ctx
    )

    final = final_of(events)
    assert final.answer == "A. B [1]."
    assert [(c.marker, c.chunk_id) for c in final.citations] == [(1, 1)]


async def test_answer_without_any_visible_source_is_rejected() -> None:
    ctx = make_context([make_chunk(1)], visible=[])
    llm, _, events = await run_script(
        [FakeLLM.call(SEARCH, query="plazo"), submit(1), submit(abstained=True)], ctx
    )

    assert payload(responses_in(llm, 2)[0])["error"] == "invalid_citations"
    assert final_of(events).status == "abstained"


async def test_text_without_calls_gets_a_nudge_and_empty_content_is_not_resent() -> None:
    def empty(_: Sequence[types.Content]) -> LLMResponse:
        return LLMResponse(
            content=types.Content(role="model", parts=[]),
            function_calls=[],
            text=None,
            usage=TokenUsage(),
            finish_reason="MALFORMED_FUNCTION_CALL",
            latency_ms=0,
            model="fake",
        )

    llm, _, events = await run_script([FakeLLM.text("hola"), empty, submit(abstained=True)])

    assert "submit_final_answer" in str(llm.calls[1].contents[-1])
    assert all(content.parts for content in llm.calls[2].contents)
    assert final_of(events).status == "abstained"


async def test_history_precedes_question() -> None:
    llm, _, _ = await run_script(
        [submit(abstained=True)], history=[HistoryTurn("¿Corte en Z5?", "11:00 [1]")]
    )
    assert [c.role for c in llm.calls[0].contents] == ["user", "model", "user"]


class HangingLLM:
    cancelled = False

    async def generate(self, **_: Any) -> LLMResponse:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        raise AssertionError("no debería llegar")


async def test_turn_timeout_emits_run_error() -> None:
    llm = HangingLLM()
    events = await collect(llm, make_context(), settings=AgentSettings(turn_timeout_s=0))

    assert isinstance(events[-1], RunError)
    assert (events[-1].code, events[-1].retryable) == ("timeout", True)
    assert llm.cancelled


async def test_closing_the_stream_cancels_the_turn() -> None:
    llm = HangingLLM()
    runner = AgentRunner(llm, ToolRegistry.default(), AgentSettings())
    stream = runner.run(question="¿Plazo?", history=[], ctx=make_context())
    async for event in stream:
        if isinstance(event, StepStarted):
            await asyncio.sleep(0)
            break
    await stream.aclose()
    assert llm.cancelled


async def _no_sleep(_: float) -> None:
    return None


def _resilient(inner: FakeLLM, limiter: AsyncTokenBucket | None = None) -> RetryingLLMClient:
    return RetryingLLMClient(
        inner,
        RetryPolicy(),
        sleep=_no_sleep,
        rng=random.Random(0),
        on_retry=forward_retry,
        rate_limiter=limiter,
    )


async def test_retries_are_emitted_live_and_traced() -> None:
    fake = FakeLLM([FakeLLM.error(429, retry_delay="3s"), submit(abstained=True)])
    events = await collect(_resilient(fake), make_context())

    [retry] = [e for e in events if isinstance(e, LLMRetry)]
    assert retry.wait_s >= 3
    assert "por minuto" in retry.reason
    assert "simulado" not in retry.reason
    assert [type(e) for e in events[:3]] == [RunStarted, StepStarted, LLMRetry]
    assert final_of(events).trace[0].retries == 1


async def test_concurrent_turns_sharing_a_client_do_not_mix_retries() -> None:
    def fail_first() -> FakeLLM:
        return FakeLLM([FakeLLM.error(503), submit(abstained=True)])

    class Router:
        """Un único cliente que atiende dos conversaciones; solo la "A" sufre un 503."""

        def __init__(self) -> None:
            self.a = _resilient(fail_first())
            self.b = _resilient(FakeLLM([submit(abstained=True)]))

        async def generate(self, **kwargs: Any) -> LLMResponse:
            await asyncio.sleep(0)
            is_a = "turno A" in str(kwargs["contents"][-1])
            return await (self.a if is_a else self.b).generate(**kwargs)

    runner = AgentRunner(Router(), ToolRegistry.default(), AgentSettings())

    async def ask(question: str) -> int:
        stream = runner.run(question=question, history=[], ctx=make_context())
        return sum([isinstance(e, LLMRetry) async for e in stream])

    assert await asyncio.gather(ask("turno A"), ask("turno B")) == [1, 0]


async def test_turns_share_the_rate_limiter() -> None:
    waits: list[float] = []
    now = 0.0

    async def sleep(seconds: float) -> None:
        nonlocal now
        waits.append(seconds)
        now += seconds

    limiter = AsyncTokenBucket(1, clock=lambda: now, sleep=sleep)
    first = await collect(_resilient(FakeLLM([submit(abstained=True)]), limiter), make_context())
    second = await collect(_resilient(FakeLLM([submit(abstained=True)]), limiter), make_context())

    assert final_of(first).trace[0].rate_limit_wait_s == 0
    assert final_of(second).trace[0].rate_limit_wait_s == pytest.approx(60)
    assert waits == [pytest.approx(60)]


@pytest.mark.parametrize(
    ("error", "code", "retryable"),
    [
        (FakeLLM.error(429, daily=True), "quota_exhausted", False),
        (FakeLLM.error(400), "llm_error", False),
        (FakeLLM.error(502), "llm_unavailable", True),
    ],
)
async def test_llm_failures_end_with_run_error(
    error: ScriptedTurn, code: str, retryable: bool
) -> None:
    events = await collect(_resilient(FakeLLM([error])), make_context())

    assert isinstance(events[-1], RunError)
    assert (events[-1].code, events[-1].retryable) == (code, retryable)
    assert "simulado" not in events[-1].message
