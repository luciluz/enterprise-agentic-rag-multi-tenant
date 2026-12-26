"""Tests del token bucket con reloj falso."""

from __future__ import annotations

import asyncio

import pytest

from copiloto.llm.rate_limit import AsyncTokenBucket


class _FakeTime:
    def __init__(self) -> None:
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def _bucket(rate: int, fake: _FakeTime) -> AsyncTokenBucket:
    return AsyncTokenBucket(rate, clock=fake.clock, sleep=fake.sleep)


async def test_request_n_plus_one_waits_within_the_minute() -> None:
    fake = _FakeTime()
    bucket = _bucket(4, fake)

    assert [await bucket.acquire() for _ in range(4)] == [0.0] * 4
    assert await bucket.acquire() == pytest.approx(15.0)


async def test_tokens_refill_without_exceeding_capacity() -> None:
    fake = _FakeTime()
    bucket = _bucket(2, fake)
    await bucket.acquire()
    await bucket.acquire()

    fake.now += 3600.0

    assert await bucket.acquire() == 0.0
    assert await bucket.acquire() == 0.0
    assert await bucket.acquire() > 0.0


async def test_concurrent_requests_are_serialized() -> None:
    fake = _FakeTime()
    bucket = _bucket(1, fake)

    await asyncio.gather(*(bucket.acquire() for _ in range(3)))

    assert fake.now == pytest.approx(120.0)


@pytest.mark.parametrize("rate", [0, -1])
def test_rejects_non_positive_rate(rate: int) -> None:
    with pytest.raises(ValueError, match="mayor que 0"):
        AsyncTokenBucket(rate)
