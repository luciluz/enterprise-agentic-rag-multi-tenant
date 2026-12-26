"""Tests de integración para la cola SKIP LOCKED: concurrencia, backoff y fallo definitivo."""

from __future__ import annotations

import asyncio
from pathlib import Path
from uuid import UUID

import psycopg
import pytest

from copiloto.db.pool import AsyncPool
from copiloto.ingestion.pipeline import (
    IngestionPipeline,
    IngestionResult,
    stage_document_for_ingestion,
)
from copiloto.ingestion.worker import IngestionWorker
from copiloto.repositories.documents import DocumentRepository
from copiloto.retrieval.embeddings import FakeEmbedder
from copiloto.settings import Settings

pytestmark = pytest.mark.integration

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


async def _setup_workspace(settings: Settings) -> UUID:
    async with (
        await psycopg.AsyncConnection.connect(settings.dsn("owner", test=True)) as conn,
        conn.transaction(),
        conn.cursor() as cur,
    ):
        await cur.execute(
            "INSERT INTO workspaces (slug, name) VALUES ('cola-ws', 'Cola WS') RETURNING id"
        )
        row = await cur.fetchone()
        assert row is not None
        ws_id: UUID = row[0]

        await cur.execute(
            """
            INSERT INTO workspace_roles (workspace_id, key, label, rank, can_manage_kb)
            VALUES (%s, 'direccion', 'Dirección', 1, true)
            """,
            (ws_id,),
        )
    return ws_id


async def test_two_concurrent_workers_never_process_same_job(
    test_settings: Settings,
    api_pool: AsyncPool,
    worker_pool: AsyncPool,
    tmp_path: Path,
) -> None:
    """Dos workers concurrentes reclaman jobs distintos gracias a FOR UPDATE SKIP LOCKED."""
    ws_id = await _setup_workspace(test_settings)

    doc1, _ = await stage_document_for_ingestion(
        api_pool=api_pool,
        workspace_id=ws_id,
        actor_role="direccion",
        filename="sample.md",
        data=(FIXTURES_DIR / "sample.md").read_bytes(),
        category="logistica",
        requested_roles=["direccion"],
        uploads_dir=tmp_path,
    )
    doc2, _ = await stage_document_for_ingestion(
        api_pool=api_pool,
        workspace_id=ws_id,
        actor_role="direccion",
        filename="sample.txt",
        data=(FIXTURES_DIR / "sample.txt").read_bytes(),
        category="compliance",
        requested_roles=["direccion"],
        uploads_dir=tmp_path,
    )

    claimed_docs: list[UUID] = []
    first_started = asyncio.Event()
    allow_finish = asyncio.Event()

    class _CoordinatedPipeline(IngestionPipeline):
        async def process(self, document_id: UUID, workspace_id: UUID) -> IngestionResult:
            claimed_docs.append(document_id)
            if len(claimed_docs) == 1:
                first_started.set()
                await allow_finish.wait()
            else:
                allow_finish.set()
            return await super().process(document_id, workspace_id)

    pipeline = _CoordinatedPipeline(worker_pool, FakeEmbedder(), base_dir=tmp_path)
    worker_a = IngestionWorker(worker_pool, pipeline, poll_interval_s=0.05)
    worker_b = IngestionWorker(worker_pool, pipeline, poll_interval_s=0.05)

    async def _run_b_after_a_claims() -> bool:
        await first_started.wait()
        return await worker_b.run_once()

    res_a, res_b = await asyncio.gather(worker_a.run_once(), _run_b_after_a_claims())

    assert res_a is True
    assert res_b is True
    assert len(claimed_docs) == 2
    assert set(claimed_docs) == {doc1.id, doc2.id}

    # No quedan jobs pendientes para ninguno de los dos workers
    assert await worker_a.run_once() is False


async def test_failed_job_reschedules_with_backoff_and_fails_document_after_three_attempts(
    test_settings: Settings,
    api_pool: AsyncPool,
    worker_pool: AsyncPool,
    tmp_path: Path,
) -> None:
    """Un fallo reprograma run_after con backoff; al 3er fallo job y documento quedan failed."""
    ws_id = await _setup_workspace(test_settings)

    # Creamos un PDF corrupto (con cabecera %PDF- para pasar MIME pero cuerpo inválido)
    corrupt_pdf = b"%PDF-1.4\ncontenido corrupto sin xref ni trailer"
    doc, job_id = await stage_document_for_ingestion(
        api_pool=api_pool,
        workspace_id=ws_id,
        actor_role="direccion",
        filename="corrupto.pdf",
        data=corrupt_pdf,
        category="comercial",
        requested_roles=["direccion"],
        uploads_dir=tmp_path,
    )

    pipeline = IngestionPipeline(worker_pool, FakeEmbedder(), base_dir=tmp_path)
    # Primer intento con backoff de 30 s para inspeccionar el estado intermedio reprogramado
    worker_slow = IngestionWorker(
        worker_pool,
        pipeline,
        poll_interval_s=0.02,
        max_attempts=3,
        base_backoff_s=30.0,
    )
    assert await worker_slow.run_once() is True

    async with worker_pool.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            "SELECT status, attempts, run_after > now(), last_error "
            "FROM ingestion_jobs WHERE id = %s",
            (job_id,),
        )
        row = await cur.fetchone()
        assert row is not None
        assert row[0] == "pending"
        assert row[1] == 1
        assert row[2] is True  # run_after reprogramado en el futuro
        assert row[3] is not None and "corrupto.pdf" in str(row[3])

        # Para no esperar 30 s en el test, adelantamos run_after a now() y corremos intentos 2 y 3
        await conn.execute("UPDATE ingestion_jobs SET run_after = now() WHERE id = %s", (job_id,))
        await conn.commit()

    worker_fast = IngestionWorker(
        worker_pool,
        pipeline,
        poll_interval_s=0.02,
        max_attempts=3,
        base_backoff_s=0.02,
    )
    await worker_fast.run_until_idle(timeout_s=5.0)

    async with worker_pool.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            "SELECT status, attempts, finished_at IS NOT NULL, last_error "
            "FROM ingestion_jobs WHERE id = %s",
            (job_id,),
        )
        final_job = await cur.fetchone()
        assert final_job is not None
        assert final_job[0] == "failed"
        assert final_job[1] == 3
        assert final_job[2] is True
        assert "corrupto.pdf" in str(final_job[3])

    doc_repo = DocumentRepository(api_pool, worker_pool)
    failed_doc = await doc_repo.get_for_worker(ws_id, doc.id)
    assert failed_doc is not None
    assert failed_doc.status == "failed"
    assert failed_doc.error is not None and "corrupto.pdf" in failed_doc.error
