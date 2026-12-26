"""Repositorio de chunks: ingesta por lote, candidatos híbridos, hidratación y contexto."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any
from uuid import UUID

import numpy as np

from copiloto.db.pool import AsyncPool
from copiloto.db.session import scoped
from copiloto.domain.context import TenantScope
from copiloto.domain.errors import DocumentNotFoundError
from copiloto.domain.models import OutlineItem, RetrievedChunk, SearchFilters
from copiloto.ingestion.chunker import ChunkDraft
from copiloto.retrieval.rrf import FusedHit

_DEFAULT_FILTERS = SearchFilters()

_HYBRID_CANDIDATES_SQL = """
WITH sem AS MATERIALIZED (
  SELECT id, embedding <=> %(qvec)s::vector(768) AS dist
  FROM chunks
  WHERE %(k_sem)s > 0
    AND %(qvec)s::vector(768) IS NOT NULL
    AND embedding IS NOT NULL
    AND workspace_id = %(ws)s
    AND allowed_roles && %(roles)s::text[]
    AND (%(category)s::text IS NULL OR category = %(category)s::text)
    AND (%(doc_id)s::uuid IS NULL OR document_id = %(doc_id)s::uuid)
  ORDER BY embedding <=> %(qvec)s::vector(768), id ASC
  LIMIT %(k_sem)s
),
lex AS (
  SELECT id, ts_rank_cd(tsv, q, 32) AS score
  FROM chunks, to_tsquery('es_unaccent', %(tsq)s::text) q
  WHERE %(k_lex)s > 0
    AND %(tsq)s::text IS NOT NULL
    AND tsv @@ q
    AND workspace_id = %(ws)s
    AND allowed_roles && %(roles)s::text[]
    AND (%(category)s::text IS NULL OR category = %(category)s::text)
    AND (%(doc_id)s::uuid IS NULL OR document_id = %(doc_id)s::uuid)
  ORDER BY score DESC, id ASC
  LIMIT %(k_lex)s
),
code AS (
  SELECT
    id,
    (
      SELECT count(*)
      FROM unnest(codes) AS c_code
      WHERE c_code = ANY(%(codes)s::text[])
    ) AS match_count
  FROM chunks
  WHERE %(k_code)s > 0
    AND cardinality(%(codes)s::text[]) > 0
    AND codes && %(codes)s::text[]
    AND workspace_id = %(ws)s
    AND allowed_roles && %(roles)s::text[]
    AND (%(category)s::text IS NULL OR category = %(category)s::text)
    AND (%(doc_id)s::uuid IS NULL OR document_id = %(doc_id)s::uuid)
  ORDER BY match_count DESC, id ASC
  LIMIT %(k_code)s
)
SELECT 'semantic' AS channel, id, row_number() OVER (ORDER BY dist ASC, id ASC) AS rnk
FROM sem
UNION ALL
SELECT 'lexical' AS channel, id, row_number() OVER (ORDER BY score DESC, id ASC) AS rnk
FROM lex
UNION ALL
SELECT 'code' AS channel, id, row_number() OVER (ORDER BY match_count DESC, id ASC) AS rnk
FROM code
ORDER BY channel, rnk
"""

_HYDRATE_COLUMNS = """
  c.id,
  c.document_id,
  d.slug,
  d.title,
  c.category,
  c.section_title,
  c.page_start,
  c.page_end,
  c.chunk_index,
  c.content,
  d.confidentiality
"""


def _row_to_retrieved(
    row: tuple[Any, ...],
    *,
    score: float = 0.0,
    ranks: Mapping[str, int] | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=int(row[0]),
        document_id=row[1],
        document_slug=str(row[2]),
        document_title=str(row[3]),
        category=str(row[4]),
        section_title=str(row[5] or ""),
        page_start=int(row[6]) if row[6] is not None else None,
        page_end=int(row[7]) if row[7] is not None else None,
        chunk_index=int(row[8]),
        content=str(row[9]),
        score=score,
        ranks=dict(ranks) if ranks is not None else {},
        confidentiality=str(row[10]),
    )


class ChunkRepository:
    """Gestiona la persistencia en lote y la recuperación segura de chunks por tenant y rol."""

    def __init__(self, api_pool: AsyncPool, worker_pool: AsyncPool | None = None) -> None:
        self._api_pool = api_pool
        self._worker_pool = worker_pool or api_pool

    async def replace_for_document_and_mark_ready(
        self,
        *,
        workspace_id: UUID,
        document_id: UUID,
        content_md: str,
        page_count: int | None,
        summary: str,
        outline: Sequence[OutlineItem],
        drafts: Sequence[ChunkDraft],
        embeddings: Sequence[Sequence[float]],
        embedding_model: str,
    ) -> int:
        """Reemplaza atómicamente los chunks del documento y pasa su estado a ready.

        Los roles y la categoría se leen acá, con la fila bloqueada: si se editaron mientras se
        calculaban los embeddings, los chunks deben nacer con los permisos nuevos.
        """
        if len(drafts) != len(embeddings):
            raise ValueError("La cantidad de chunks y de embeddings debe coincidir")

        worker_scope = TenantScope(workspace_id=workspace_id, role=None)
        outline_json = json.dumps([item.to_dict() for item in outline], ensure_ascii=False)

        draft_params = [
            (
                draft.index,
                draft.page_start,
                draft.page_end,
                draft.section_path,
                draft.section_title,
                draft.block_types,
                draft.content,
                draft.char_start,
                draft.char_end,
                draft.token_estimate,
                draft.codes,
                np.asarray(vec, dtype=np.float32),
                embedding_model,
            )
            for draft, vec in zip(drafts, embeddings, strict=True)
        ]

        async with scoped(self._worker_pool, worker_scope) as conn, conn.cursor() as cur:
            await cur.execute(
                """
                SELECT allowed_roles, category
                FROM documents
                WHERE workspace_id = %s AND id = %s
                FOR UPDATE
                """,
                (workspace_id, document_id),
            )
            current = await cur.fetchone()
            if current is None:
                raise DocumentNotFoundError(f"El documento {document_id} se borró al indexarlo.")

            await cur.execute(
                "DELETE FROM chunks WHERE workspace_id = %s AND document_id = %s",
                (workspace_id, document_id),
            )

            if draft_params:
                await cur.executemany(
                    """
                    INSERT INTO chunks (
                      workspace_id, document_id, allowed_roles, category,
                      chunk_index, page_start, page_end,
                      section_path, section_title, block_types, content,
                      char_start, char_end, token_estimate, codes,
                      embedding, embedding_model
                    ) VALUES (
                      %s, %s, %s, %s,
                      %s, %s, %s,
                      %s, %s, %s, %s,
                      %s, %s, %s, %s,
                      %s, %s
                    )
                    """,
                    [(workspace_id, document_id, *current, *params) for params in draft_params],
                )

            await cur.execute(
                """
                UPDATE documents
                SET status = 'ready',
                    error = NULL,
                    page_count = %s,
                    summary = %s,
                    outline = %s::jsonb,
                    content_md = %s,
                    chunk_count = %s,
                    updated_at = now()
                WHERE workspace_id = %s
                  AND id = %s
                """,
                (
                    page_count,
                    summary,
                    outline_json,
                    content_md,
                    len(drafts),
                    workspace_id,
                    document_id,
                ),
            )

        return len(drafts)

    async def hybrid_candidates(
        self,
        scope: TenantScope,
        *,
        query_embedding: Sequence[float] | None,
        tsquery: str | None,
        codes: Sequence[str],
        filters: SearchFilters = _DEFAULT_FILTERS,
        k_sem: int = 40,
        k_lex: int = 40,
        k_code: int = 10,
    ) -> dict[str, list[int]]:
        """Ejecuta los 3 canales (vector, FTS y códigos) en un solo round-trip bajo WHERE + RLS."""
        empty_rankings: dict[str, list[int]] = {"semantic": [], "lexical": [], "code": []}
        if not scope.role:
            return empty_rankings

        roles = [scope.role]
        qvec = (
            np.asarray(query_embedding, dtype=np.float32)
            if query_embedding is not None and k_sem > 0
            else None
        )

        async with scoped(self._api_pool, scope) as conn, conn.cursor() as cur:
            doc_id: UUID | None = None
            if filters.document_slug is not None:
                await cur.execute(
                    """
                    SELECT id
                    FROM documents
                    WHERE workspace_id = %s
                      AND allowed_roles && %s::text[]
                      AND slug = %s
                    """,
                    (scope.workspace_id, roles, filters.document_slug),
                )
                doc_row = await cur.fetchone()
                if doc_row is None:
                    # Si el slug no existe o no es visible para el rol, devolvemos vacío sin error.
                    return empty_rankings
                doc_id = doc_row[0]

            if qvec is not None:
                await cur.execute("SET LOCAL hnsw.ef_search = 100")
                await cur.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")

            await cur.execute(
                _HYBRID_CANDIDATES_SQL,
                {
                    "ws": scope.workspace_id,
                    "roles": roles,
                    "category": filters.category,
                    "doc_id": doc_id,
                    "qvec": qvec,
                    "k_sem": max(0, k_sem),
                    "tsq": tsquery if k_lex > 0 else None,
                    "k_lex": max(0, k_lex),
                    "codes": list(codes) if k_code > 0 else [],
                    "k_code": max(0, k_code),
                },
            )
            rows = await cur.fetchall()

        rankings: dict[str, list[int]] = {"semantic": [], "lexical": [], "code": []}
        for channel, chunk_id, _rnk in rows:
            ch_key = str(channel)
            if ch_key in rankings:
                rankings[ch_key].append(int(chunk_id))
        return rankings

    async def get_visible(
        self,
        scope: TenantScope,
        chunk_ids: Sequence[int],
    ) -> dict[int, RetrievedChunk]:
        """Hidrata un conjunto de chunk_ids devolviendo únicamente los visibles bajo WHERE + RLS."""
        if not chunk_ids or not scope.role:
            return {}

        roles = [scope.role]
        unique_ids = list(dict.fromkeys(int(cid) for cid in chunk_ids))

        async with scoped(self._api_pool, scope) as conn, conn.cursor() as cur:
            await cur.execute(
                f"""
                SELECT {_HYDRATE_COLUMNS}
                FROM chunks c
                JOIN documents d
                  ON d.id = c.document_id
                 AND d.workspace_id = c.workspace_id
                WHERE c.workspace_id = %s
                  AND c.allowed_roles && %s::text[]
                  AND d.allowed_roles && %s::text[]
                  AND c.id = ANY(%s)
                """,
                (scope.workspace_id, roles, roles, unique_ids),
            )
            rows = await cur.fetchall()

        return {int(row[0]): _row_to_retrieved(row) for row in rows}

    async def hydrate(
        self,
        scope: TenantScope,
        hits: Sequence[FusedHit],
    ) -> list[RetrievedChunk]:
        """Hidrata FusedHits preservando su orden de ranking, score RRF y ranks por canal."""
        if not hits:
            return []

        visible_map = await self.get_visible(scope, [h.chunk_id for h in hits])
        hydrated: list[RetrievedChunk] = []
        for hit in hits:
            base = visible_map.get(hit.chunk_id)
            if base is None:
                continue
            hydrated.append(replace(base, score=hit.score, ranks=dict(hit.ranks)))
        return hydrated

    async def neighbors(
        self,
        scope: TenantScope,
        chunk_id: int,
        before: int = 1,
        after: int = 1,
    ) -> list[RetrievedChunk]:
        """Devuelve el chunk objetivo y sus vecinos contiguos dentro del mismo documento."""
        if not scope.role:
            return []

        roles = [scope.role]
        safe_before = max(0, before)
        safe_after = max(0, after)

        async with scoped(self._api_pool, scope) as conn, conn.cursor() as cur:
            await cur.execute(
                """
                SELECT document_id, chunk_index
                FROM chunks
                WHERE workspace_id = %s
                  AND allowed_roles && %s::text[]
                  AND id = %s
                """,
                (scope.workspace_id, roles, chunk_id),
            )
            anchor = await cur.fetchone()
            if anchor is None:
                return []

            doc_id: UUID = anchor[0]
            center_idx = int(anchor[1])
            low_idx = max(0, center_idx - safe_before)
            high_idx = center_idx + safe_after

        return await self.by_index(scope, doc_id, low_idx, high_idx)

    async def by_index(
        self, scope: TenantScope, document_id: UUID, first: int, last: int
    ) -> list[RetrievedChunk]:
        """Devuelve los chunks visibles de un documento con índice entre `first` y `last`."""
        if not scope.role:
            return []

        roles = [scope.role]
        async with scoped(self._api_pool, scope) as conn, conn.cursor() as cur:
            await cur.execute(
                f"""
                SELECT {_HYDRATE_COLUMNS}
                FROM chunks c
                JOIN documents d
                  ON d.id = c.document_id
                 AND d.workspace_id = c.workspace_id
                WHERE c.workspace_id = %s
                  AND c.allowed_roles && %s::text[]
                  AND d.allowed_roles && %s::text[]
                  AND c.document_id = %s
                  AND c.chunk_index BETWEEN %s AND %s
                ORDER BY c.chunk_index ASC
                """,
                (scope.workspace_id, roles, roles, document_id, first, last),
            )
            rows = await cur.fetchall()
        return [_row_to_retrieved(row) for row in rows]

    async def section(
        self,
        scope: TenantScope,
        chunk_id: int,
        max_chunks: int = 8,
    ) -> list[RetrievedChunk]:
        """Devuelve hasta max_chunks de la misma sección jerárquica (section_path) del chunk."""
        if not scope.role or max_chunks <= 0:
            return []

        roles = [scope.role]
        async with scoped(self._api_pool, scope) as conn, conn.cursor() as cur:
            await cur.execute(
                """
                SELECT document_id, chunk_index, section_path
                FROM chunks
                WHERE workspace_id = %s
                  AND allowed_roles && %s::text[]
                  AND id = %s
                """,
                (scope.workspace_id, roles, chunk_id),
            )
            anchor = await cur.fetchone()
            if anchor is None:
                return []

            doc_id: UUID = anchor[0]
            anchor_idx = int(anchor[1])
            anchor_path: list[str] = [str(p) for p in (anchor[2] or [])]

            if anchor_path:
                await cur.execute(
                    f"""
                    SELECT {_HYDRATE_COLUMNS}
                    FROM chunks c
                    JOIN documents d
                      ON d.id = c.document_id
                     AND d.workspace_id = c.workspace_id
                    WHERE c.workspace_id = %s
                      AND c.allowed_roles && %s::text[]
                      AND d.allowed_roles && %s::text[]
                      AND c.document_id = %s
                      AND c.section_path[1 : cardinality(%s::text[])] = %s::text[]
                    ORDER BY c.chunk_index ASC
                    """,
                    (
                        scope.workspace_id,
                        roles,
                        roles,
                        doc_id,
                        anchor_path,
                        anchor_path,
                    ),
                )
            else:
                await cur.execute(
                    f"""
                    SELECT {_HYDRATE_COLUMNS}
                    FROM chunks c
                    JOIN documents d
                      ON d.id = c.document_id
                     AND d.workspace_id = c.workspace_id
                    WHERE c.workspace_id = %s
                      AND c.allowed_roles && %s::text[]
                      AND d.allowed_roles && %s::text[]
                      AND c.document_id = %s
                      AND cardinality(c.section_path) = 0
                    ORDER BY c.chunk_index ASC
                    """,
                    (scope.workspace_id, roles, roles, doc_id),
                )
            rows = await cur.fetchall()

        all_in_section = [_row_to_retrieved(row) for row in rows]
        if len(all_in_section) <= max_chunks:
            return all_in_section

        # Centramos la ventana de tamaño max_chunks alrededor del chunk consultado
        pos = next(
            (i for i, item in enumerate(all_in_section) if item.chunk_index == anchor_idx),
            0,
        )
        half = max_chunks // 2
        start = max(0, min(pos - half, len(all_in_section) - max_chunks))
        return all_in_section[start : start + max_chunks]
