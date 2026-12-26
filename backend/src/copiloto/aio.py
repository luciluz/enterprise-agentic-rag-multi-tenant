"""Utilidades de asyncio compartidas por el servicio de chat y la capa SSE."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator


async def iter_with_idle[T](
    source: AsyncIterator[T], interval_s: float
) -> AsyncGenerator[T | None]:
    """Reemite `source` e intercala un `None` por cada `interval_s` sin elementos.

    A diferencia de `asyncio.wait_for`, la espera no cancela el elemento en curso.
    """
    end = object()

    async def _next() -> T | object:
        return await anext(source, end)

    pending: asyncio.Task[T | object] | None = None
    try:
        while True:
            pending = asyncio.create_task(_next())
            while not (await asyncio.wait({pending}, timeout=interval_s))[0]:
                yield None
            item = pending.result()
            if item is end:
                return
            yield item  # type: ignore[misc]
    finally:
        if pending is not None and not pending.done():
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
