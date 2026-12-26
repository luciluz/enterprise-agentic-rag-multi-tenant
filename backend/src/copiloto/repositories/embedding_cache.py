"""Repositorio para el cache persistente de embeddings en PostgreSQL."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from copiloto.db.pool import AsyncPool


def vector_to_list(raw_vec: Any) -> list[float]:
    """Convierte un pgvector.Vector o ndarray devuelto por psycopg en list[float]."""
    if hasattr(raw_vec, "to_list"):
        return [float(x) for x in raw_vec.to_list()]
    return [float(x) for x in raw_vec]


class EmbeddingCacheRepository:
    """Almacena y recupera vectores por (content_sha256, model, dim, task_type)."""

    def __init__(self, pool: AsyncPool) -> None:
        self._pool = pool

    async def get_many(
        self,
        hashes: Sequence[str],
        *,
        model: str,
        dim: int,
        task_type: str,
    ) -> dict[str, list[float]]:
        """Recupera en una sola consulta los embeddings existentes para los hashes pedidos."""
        if not hashes:
            return {}

        unique_hashes = list(dict.fromkeys(hashes))
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                """
                SELECT content_sha256, embedding
                FROM embedding_cache
                WHERE content_sha256 = ANY(%s)
                  AND model = %s
                  AND dim = %s
                  AND task_type = %s
                """,
                (unique_hashes, model, dim, task_type),
            )
            rows = await cur.fetchall()

        found: dict[str, list[float]] = {}
        for sha, raw_vec in rows:
            found[str(sha)] = vector_to_list(raw_vec)
        return found

    async def put_many(
        self,
        entries: Mapping[str, Sequence[float]],
        *,
        model: str,
        dim: int,
        task_type: str,
    ) -> None:
        """Inserta nuevos embeddings ignorando colisiones concurrentes."""
        if not entries:
            return

        params = [
            (sha, model, dim, task_type, np.asarray(vec, dtype=np.float32))
            for sha, vec in entries.items()
        ]
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await cur.executemany(
                """
                INSERT INTO embedding_cache (content_sha256, model, dim, task_type, embedding)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (content_sha256, model, dim, task_type) DO NOTHING
                """,
                params,
            )
