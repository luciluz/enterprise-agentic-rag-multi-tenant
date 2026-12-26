"""Repositorio de chunks: escritura transaccional por lote para ingesta."""

from __future__ import annotations

import json
from collections.abc import Sequence
from uuid import UUID

import numpy as np

from copiloto.db.pool import AsyncPool
from copiloto.db.session import scoped
from copiloto.domain.context import TenantScope
from copiloto.domain.models import OutlineItem
from copiloto.ingestion.chunker import ChunkDraft


class ChunkRepository:
    """Gestiona la persistencia en lote de chunks y consultas seguras por tenant/rol."""

    def __init__(self, api_pool: AsyncPool, worker_pool: AsyncPool | None = None) -> None:
        self._api_pool = api_pool
        self._worker_pool = worker_pool or api_pool

    async def replace_for_document_and_mark_ready(
        self,
        *,
        workspace_id: UUID,
        document_id: UUID,
        allowed_roles: Sequence[str],
        category: str,
        content_md: str,
        page_count: int | None,
        summary: str,
        outline: Sequence[OutlineItem],
        drafts: Sequence[ChunkDraft],
        embeddings: Sequence[Sequence[float]],
        embedding_model: str,
    ) -> int:
        """Reemplaza atómicamente los chunks del documento y pasa su estado a ready."""
        if len(drafts) != len(embeddings):
            raise ValueError("La cantidad de chunks y de embeddings debe coincidir")

        worker_scope = TenantScope(workspace_id=workspace_id, role=None)
        roles_list = list(allowed_roles)
        outline_json = json.dumps([item.to_dict() for item in outline], ensure_ascii=False)

        rows_params = [
            (
                workspace_id,
                document_id,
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
                roles_list,
                category,
                np.asarray(vec, dtype=np.float32),
                embedding_model,
            )
            for draft, vec in zip(drafts, embeddings, strict=True)
        ]

        async with scoped(self._worker_pool, worker_scope) as conn, conn.cursor() as cur:
            await cur.execute(
                "DELETE FROM chunks WHERE workspace_id = %s AND document_id = %s",
                (workspace_id, document_id),
            )

            if rows_params:
                await cur.executemany(
                    """
                    INSERT INTO chunks (
                      workspace_id, document_id, chunk_index, page_start, page_end,
                      section_path, section_title, block_types, content,
                      char_start, char_end, token_estimate, codes,
                      allowed_roles, category, embedding, embedding_model
                    ) VALUES (
                      %s, %s, %s, %s, %s,
                      %s, %s, %s, %s,
                      %s, %s, %s, %s,
                      %s, %s, %s, %s
                    )
                    """,
                    rows_params,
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
