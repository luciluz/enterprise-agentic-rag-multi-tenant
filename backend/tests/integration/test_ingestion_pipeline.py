"""Tests de integración del pipeline de ingesta, cache de embeddings, duplicados y reindex."""

from __future__ import annotations

import math
from pathlib import Path
from uuid import UUID

import psycopg
import pytest

from copiloto.db.pool import AsyncPool
from copiloto.db.session import scoped
from copiloto.domain.context import TenantScope
from copiloto.domain.errors import DuplicateDocumentError
from copiloto.ingestion.pipeline import IngestionPipeline, stage_document_for_ingestion
from copiloto.ingestion.worker import IngestionWorker
from copiloto.repositories.documents import DocumentRepository
from copiloto.repositories.embedding_cache import EmbeddingCacheRepository, vector_to_list
from copiloto.retrieval.embeddings import CachedEmbedder, FakeEmbedder
from copiloto.settings import Settings

pytestmark = pytest.mark.integration

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


async def _create_test_workspace(settings: Settings) -> UUID:
    async with (
        await psycopg.AsyncConnection.connect(settings.dsn("owner", test=True)) as conn,
        conn.transaction(),
        conn.cursor() as cur,
    ):
        await cur.execute(
            "INSERT INTO workspaces (slug, name) "
            "VALUES ('dist-ingesta', 'Dist Ingesta') RETURNING id"
        )
        row = await cur.fetchone()
        assert row is not None
        ws_id: UUID = row[0]

        await cur.execute(
            """
            INSERT INTO workspace_roles (workspace_id, key, label, rank, can_manage_kb)
            VALUES
              (%s, 'vendedor', 'Vendedor', 1, false),
              (%s, 'supervisor', 'Supervisor', 2, false),
              (%s, 'direccion', 'Dirección', 3, true)
            """,
            (ws_id, ws_id, ws_id),
        )
    return ws_id


async def test_full_ingestion_duplicate_rejection_and_cached_reindex(
    test_settings: Settings,
    api_pool: AsyncPool,
    worker_pool: AsyncPool,
    tmp_path: Path,
) -> None:
    """Ingesta sample.pdf -> ready con embeddings 768d, rechaza duplicado y reindexa con cache."""
    ws_id = await _create_test_workspace(test_settings)
    pdf_bytes = (FIXTURES_DIR / "sample.pdf").read_bytes()

    fake_embedder = FakeEmbedder()
    cached_embedder = CachedEmbedder(fake_embedder, EmbeddingCacheRepository(worker_pool))
    pipeline = IngestionPipeline(worker_pool, cached_embedder, base_dir=tmp_path)
    worker = IngestionWorker(worker_pool, pipeline, poll_interval_s=0.05)

    doc, _ = await stage_document_for_ingestion(
        api_pool=api_pool,
        workspace_id=ws_id,
        actor_role="direccion",
        filename="sample.pdf",
        data=pdf_bytes,
        category="comercial",
        requested_roles=["vendedor"],
        uploads_dir=tmp_path,
        title="Política y Catálogo 2026",
    )
    # La regla §2.3 agrega siempre los roles con can_manage_kb=true ('direccion')
    assert doc.allowed_roles == ["vendedor", "direccion"]

    await worker.run_until_idle(timeout_s=10.0)
    first_embed_calls = fake_embedder.document_calls
    assert first_embed_calls == 1

    doc_repo = DocumentRepository(api_pool, worker_pool)
    admin_scope = TenantScope(ws_id, "direccion")
    ready_doc = await doc_repo.get_by_id(admin_scope, doc.id)
    assert ready_doc is not None
    assert ready_doc.status == "ready"
    assert ready_doc.chunk_count >= 2
    assert ready_doc.page_count == 2
    assert ready_doc.summary != ""
    assert len(ready_doc.outline) >= 2
    assert ready_doc.content_md is not None

    # Verificamos chunks, tsv no vacío y embeddings 768d con norma L2 ≈ 1
    async with scoped(api_pool, TenantScope(ws_id, "vendedor")) as conn, conn.cursor() as cur:
        await cur.execute(
            """
            SELECT content, char_start, char_end, codes, embedding, length(tsv::text)
            FROM chunks
            WHERE document_id = %s
            ORDER BY chunk_index
            """,
            (doc.id,),
        )
        chunk_rows = await cur.fetchall()

    assert len(chunk_rows) == ready_doc.chunk_count
    all_codes: set[str] = set()
    for content, c_start, c_end, codes, emb, tsv_len in chunk_rows:
        assert ready_doc.content_md[int(c_start) : int(c_end)] == str(content)
        assert int(tsv_len) > 0
        vec = vector_to_list(emb)
        assert len(vec) == 768
        norm = math.sqrt(sum(v * v for v in vec))
        assert norm == pytest.approx(1.0, abs=1e-5)
        all_codes.update(str(c) for c in codes)

    assert {"ALM-ACE-0450", "LIM-LAV-2210", "FR-DEV-03", "ART-5.3"}.issubset(all_codes)

    # Una segunda subida del mismo archivo en el mismo workspace se rechaza por duplicado (sha256)
    with pytest.raises(DuplicateDocumentError):
        await stage_document_for_ingestion(
            api_pool=api_pool,
            workspace_id=ws_id,
            actor_role="direccion",
            filename="copia_sample.pdf",
            data=pdf_bytes,
            category="comercial",
            requested_roles=["vendedor"],
            uploads_dir=tmp_path,
        )

    # Reindex reemplaza los chunks dejando la misma cantidad y aprovecha embedding_cache
    await doc_repo.reindex(admin_scope, doc.id)
    await worker.run_until_idle(timeout_s=10.0)

    reindexed_doc = await doc_repo.get_by_id(admin_scope, doc.id)
    assert reindexed_doc is not None
    assert reindexed_doc.status == "ready"
    assert reindexed_doc.chunk_count == ready_doc.chunk_count
    # Todos los embed_text ya estaban en embedding_cache => 0 llamadas nuevas al embedder interno
    assert fake_embedder.document_calls == first_embed_calls
