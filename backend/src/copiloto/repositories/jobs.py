"""Cola transaccional de trabajos de ingesta en PostgreSQL usando FOR UPDATE SKIP LOCKED."""

from __future__ import annotations

from uuid import UUID

from copiloto.db.pool import AsyncPool
from copiloto.db.session import scoped
from copiloto.domain.context import TenantScope
from copiloto.domain.models import IngestionJob


class JobRepository:
    """Operaciones atómicas de encolado, reclamo concurrente, cierre y reintento con backoff."""

    def __init__(self, worker_pool: AsyncPool, api_pool: AsyncPool | None = None) -> None:
        self._worker_pool = worker_pool
        self._api_pool = api_pool or worker_pool

    async def enqueue(self, *, workspace_id: UUID, document_id: UUID) -> int:
        """Encola un nuevo trabajo en estado pending usando el pool de API."""
        async with self._api_pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO ingestion_jobs (workspace_id, document_id, status)
                VALUES (%s, %s, 'pending')
                RETURNING id
                """,
                (workspace_id, document_id),
            )
            row = await cur.fetchone()
            assert row is not None
            return int(row[0])

    async def claim_next(self) -> IngestionJob | None:
        """Reclama el próximo job listo sin bloquear a otros workers (FOR UPDATE SKIP LOCKED)."""
        async with (
            self._worker_pool.connection() as conn,
            conn.transaction(),
            conn.cursor() as cur,
        ):
            await cur.execute(
                """
                WITH next_job AS (
                  SELECT id
                  FROM ingestion_jobs
                  WHERE status = 'pending'
                    AND run_after <= now()
                  ORDER BY run_after ASC, id ASC
                  FOR UPDATE SKIP LOCKED
                  LIMIT 1
                )
                UPDATE ingestion_jobs j
                SET status = 'running',
                    attempts = j.attempts + 1,
                    locked_at = now()
                FROM next_job
                WHERE j.id = next_job.id
                RETURNING j.id, j.workspace_id, j.document_id, j.status,
                          j.attempts, j.run_after, j.last_error
                """
            )
            row = await cur.fetchone()

        if row is None:
            return None
        return IngestionJob(
            id=int(row[0]),
            workspace_id=row[1],
            document_id=row[2],
            status=str(row[3]),
            attempts=int(row[4]),
            run_after=row[5],
            last_error=str(row[6]) if row[6] is not None else None,
        )

    async def complete(self, job_id: int) -> None:
        """Marca un trabajo como completado exitosamente."""
        async with self._worker_pool.connection() as conn, conn.transaction():
            await conn.execute(
                """
                UPDATE ingestion_jobs
                SET status = 'done',
                    finished_at = now(),
                    last_error = NULL
                WHERE id = %s
                """,
                (job_id,),
            )

    async def release(self, job_id: int) -> None:
        """Devuelve a la cola un job interrumpido, sin contar el intento."""
        async with self._worker_pool.connection() as conn, conn.transaction():
            await conn.execute(
                """
                UPDATE ingestion_jobs
                SET status = 'pending',
                    attempts = GREATEST(attempts - 1, 0),
                    locked_at = NULL
                WHERE id = %s AND status = 'running'
                """,
                (job_id,),
            )

    async def fail(
        self,
        job_id: int,
        *,
        workspace_id: UUID,
        document_id: UUID,
        error: str,
        attempts: int,
        max_attempts: int = 3,
        base_backoff_s: float = 2.0,
    ) -> bool:
        """Reprograma el job con backoff exponencial o lo marca failed tras max_attempts."""
        if attempts < max_attempts:
            delay_s = float(base_backoff_s * (2 ** max(0, attempts - 1)))
            async with self._worker_pool.connection() as conn, conn.transaction():
                await conn.execute(
                    """
                    UPDATE ingestion_jobs
                    SET status = 'pending',
                        run_after = now() + make_interval(secs => %s),
                        last_error = %s,
                        locked_at = NULL
                    WHERE id = %s
                    """,
                    (delay_s, error, job_id),
                )
            return False

        worker_scope = TenantScope(workspace_id=workspace_id, role=None)
        async with scoped(self._worker_pool, worker_scope) as conn:
            await conn.execute(
                """
                UPDATE ingestion_jobs
                SET status = 'failed',
                    finished_at = now(),
                    last_error = %s
                WHERE id = %s
                """,
                (error, job_id),
            )
            await conn.execute(
                """
                UPDATE documents
                SET status = 'failed',
                    error = %s,
                    updated_at = now()
                WHERE workspace_id = %s
                  AND id = %s
                """,
                (error, workspace_id, document_id),
            )
        return True

    async def count_active(self) -> int:
        """Cuenta cuántos jobs siguen pendientes (incluso con backoff futuro) o en ejecución."""
        async with self._worker_pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                "SELECT count(*) FROM ingestion_jobs WHERE status IN ('pending', 'running')"
            )
            row = await cur.fetchone()
        return int(row[0]) if row is not None else 0
