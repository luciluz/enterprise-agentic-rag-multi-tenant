"""Tests offline de RetryingLLMClient, parse_retry_info y la política de reintentos."""

from __future__ import annotations

import random
from collections.abc import Sequence
from typing import Any

import httpx2
import pytest
from google.genai import errors as genai_errors
from google.genai import types

from copiloto.llm.errors import (
    LLMQuotaExhausted,
    LLMRateLimited,
    LLMRequestError,
    LLMUnavailable,
)
from copiloto.llm.fake import FakeLLM
from copiloto.llm.protocol import LLMClient, LLMResponse
from copiloto.llm.rate_limit import AsyncTokenBucket
from copiloto.llm.retry import RetryEvent, RetryingLLMClient, RetryPolicy, parse_retry_info

OK = FakeLLM.call("ping", value="hola")


class _Sleeper:
    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


async def _generate(client: LLMClient) -> LLMResponse:
    return await client.generate(
        system_instruction="sistema",
        contents=[types.Content(role="user", parts=[types.Part.from_text(text="hola")])],
        tools=[],
    )


def _client(
    fake: LLMClient, sleeper: _Sleeper, policy: RetryPolicy | None = None, **kwargs: Any
) -> RetryingLLMClient:
    return RetryingLLMClient(
        fake, policy or RetryPolicy(), sleep=sleeper, rng=random.Random(7), **kwargs
    )


async def test_429_waits_at_least_retry_delay() -> None:
    fake, sleeper = FakeLLM([FakeLLM.error(429, retry_delay="17s"), OK]), _Sleeper()

    response = await _generate(_client(fake, sleeper))

    assert response.function_calls[0].name == "ping"
    assert len(sleeper.waits) == 1
    assert 17.0 <= sleeper.waits[0] <= 17.0 * 1.25


async def test_503_backoff_is_exponential_with_bounded_jitter() -> None:
    fake, sleeper = FakeLLM([FakeLLM.error(503)] * 4 + [OK]), _Sleeper()

    await _generate(_client(fake, sleeper))

    assert len(sleeper.waits) == 4
    for wait, base in zip(sleeper.waits, (2.0, 4.0, 8.0, 16.0), strict=True):
        assert base <= wait <= base * 1.25
    assert any(w not in (2.0, 4.0, 8.0, 16.0) for w in sleeper.waits)


async def test_backoff_is_capped_by_max_delay() -> None:
    policy = RetryPolicy(max_attempts=4, base_delay_s=10.0, max_delay_s=15.0)
    fake, sleeper = FakeLLM([FakeLLM.error(500)] * 3 + [OK]), _Sleeper()

    await _generate(_client(fake, sleeper, policy))

    assert all(w <= 15.0 * 1.25 for w in sleeper.waits)


@pytest.mark.parametrize(("code", "expected"), [(429, LLMRateLimited), (503, LLMUnavailable)])
async def test_respects_max_attempts(code: int, expected: type[Exception]) -> None:
    fake, sleeper = FakeLLM([FakeLLM.error(code)] * 3), _Sleeper()

    with pytest.raises(expected):
        await _generate(_client(fake, sleeper, RetryPolicy(max_attempts=3)))

    assert len(fake.calls) == 3
    assert len(sleeper.waits) == 2


async def test_respects_max_total_wait() -> None:
    policy = RetryPolicy(max_attempts=10, max_total_wait_s=50.0)
    fake, sleeper = FakeLLM([FakeLLM.error(429, retry_delay="20s")] * 10), _Sleeper()

    with pytest.raises(LLMRateLimited):
        await _generate(_client(fake, sleeper, policy))

    assert len(sleeper.waits) == 2
    assert sum(sleeper.waits) <= 50.0


@pytest.mark.parametrize("code", [400, 403, 404])
async def test_client_errors_are_not_retried(code: int) -> None:
    fake, sleeper = FakeLLM([FakeLLM.error(code), OK]), _Sleeper()

    with pytest.raises(LLMRequestError):
        await _generate(_client(fake, sleeper))

    assert len(fake.calls) == 1
    assert sleeper.waits == []


async def test_daily_quota_fails_fast_even_with_retry_delay() -> None:
    fake, sleeper = FakeLLM([FakeLLM.error(429, retry_delay="5s", daily=True), OK]), _Sleeper()

    with pytest.raises(LLMQuotaExhausted, match="cuota diaria"):
        await _generate(_client(fake, sleeper))

    assert len(fake.calls) == 1
    assert sleeper.waits == []


async def test_on_retry_receives_event_before_sleeping() -> None:
    events: list[RetryEvent] = []
    sleeper = _Sleeper()

    async def on_retry(event: RetryEvent) -> None:
        assert len(sleeper.waits) == len(events)
        events.append(event)

    fake = FakeLLM([FakeLLM.error(429, retry_delay="3s"), FakeLLM.error(503), OK])
    await _generate(_client(fake, sleeper, on_retry=on_retry))

    assert [(e.attempt, e.status_code) for e in events] == [(1, 429), (2, 503)]
    assert [e.wait_s for e in events] == sleeper.waits
    assert events[0].reason == "Error simulado 429"


async def test_network_failures_are_retried() -> None:
    class _Flaky:
        def __init__(self) -> None:
            self.attempts = 0
            self._ok = FakeLLM([OK])

        async def generate(self, **kwargs: Any) -> LLMResponse:
            self.attempts += 1
            if self.attempts == 1:
                raise httpx2.ConnectError("sin conexión")
            return await self._ok.generate(**kwargs)

    events: list[RetryEvent] = []

    async def on_retry(event: RetryEvent) -> None:
        events.append(event)

    flaky = _Flaky()
    await _generate(_client(flaky, _Sleeper(), on_retry=on_retry))

    assert flaky.attempts == 2
    assert events[0].status_code == 0


async def test_every_attempt_goes_through_rate_limiter() -> None:
    now = 0.0

    async def advance(seconds: float) -> None:
        nonlocal now
        now += seconds

    # 1 request por minuto: el reintento debe esperar un token nuevo.
    bucket = AsyncTokenBucket(1, clock=lambda: now, sleep=advance)
    fake = FakeLLM([FakeLLM.error(503), OK])

    response = await _generate(_client(fake, _Sleeper(), rate_limiter=bucket))

    assert response.rate_limit_wait_s == pytest.approx(60.0)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("17s", 17.0), ("1.5s", 1.5), (None, None), ("pronto", None)],
)
def test_parse_retry_delay_is_tolerant(raw: str | None, expected: float | None) -> None:
    turn = FakeLLM.error(429, retry_delay=raw)
    assert turn.error is not None
    hint = parse_retry_info(turn.error)
    assert hint.retry_after_s == expected
    assert hint.is_daily_quota is False


@pytest.mark.parametrize("details", [None, "texto", [], {"error": "x"}, {"error": {"details": 3}}])
def test_parse_retry_info_survives_unexpected_shapes(details: Any) -> None:
    err = genai_errors.APIError(429, {})
    err.details = details
    hint = parse_retry_info(err)
    assert hint.retry_after_s is None
    assert hint.is_daily_quota is False


async def test_fake_llm_records_calls_and_supports_responders() -> None:
    seen: list[int] = []

    def responder(contents: Sequence[types.Content]) -> LLMResponse:
        seen.append(len(contents))
        turn = FakeLLM.parallel(("a", {"x": 1}), ("b", {}))
        assert turn.response is not None
        return turn.response

    fake = FakeLLM([responder, FakeLLM.text("listo")])
    first = await _generate(fake)
    second = await _generate(fake)

    assert seen == [1]
    assert [c.name for c in first.function_calls] == ["a", "b"]
    assert second.text == "listo"
    assert second.function_calls == []
    assert fake.calls[0].system_instruction == "sistema"
    with pytest.raises(AssertionError, match="guion"):
        await _generate(fake)
