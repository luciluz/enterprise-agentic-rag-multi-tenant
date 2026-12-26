"""Limitador de tasa asíncrono basado en Token Bucket para cuidar el Free Tier."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable


class AsyncTokenBucket:
    """Regula la cadencia de solicitudes por minuto con reloj y sleep inyectables para tests."""

    def __init__(
        self,
        rate_per_minute: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if rate_per_minute <= 0:
            raise ValueError("rate_per_minute debe ser mayor que 0")
        self._capacity = float(rate_per_minute)
        self._refill_per_sec = float(rate_per_minute) / 60.0
        self._tokens = float(rate_per_minute)
        self._clock = clock
        self._sleep = sleep
        self._last_refill = clock()
        self._lock = asyncio.Lock()

    def _refill(self, now: float) -> None:
        elapsed = max(0.0, now - self._last_refill)
        if elapsed > 0:
            self._tokens = min(self._capacity, self._tokens + elapsed * self._refill_per_sec)
            self._last_refill = now

    async def acquire(self) -> float:
        """Consume un token esperando lo necesario y devuelve los segundos esperados."""
        total_waited = 0.0
        async with self._lock:
            while True:
                now = self._clock()
                self._refill(now)
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return total_waited

                deficit = 1.0 - self._tokens
                wait_s = deficit / self._refill_per_sec
                await self._sleep(wait_s)
                total_waited += wait_s
