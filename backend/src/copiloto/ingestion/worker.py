"""Worker asíncrono de ingesta sobre la cola en PostgreSQL (FOR UPDATE SKIP LOCKED)."""

from __future__ import annotations

import asyncio
import logging

from copiloto.db.pool import AsyncPool
from copiloto.ingestion.pipeline import IngestionPipeline
from copiloto.repositories.jobs import JobRepository

logger = logging.getLogger(__name__)


class IngestionWorker:
    """Consume trabajos de ingestion_jobs aplicando reintentos con backoff exponencial."""

    def __init__(
        self,
        pool: AsyncPool,
        pipeline: IngestionPipeline,
        poll_interval_s: float = 1.0,
        max_attempts: int = 3,
        base_backoff_s: float = 2.0,
    ) -> None:
        self._pool = pool
        self._pipeline = pipeline
        self._poll_interval_s = max(0.01, poll_interval_s)
        self._max_attempts = max(1, max_attempts)
        self._base_backoff_s = max(0.0, base_backoff_s)
        self._jobs = JobRepository(pool)

    async def run_once(self) -> bool:
        """Reclama y procesa a lo sumo un job listo; devuelve True si procesó alguno."""
        job = await self._jobs.claim_next()
        if job is None:
            return False

        try:
            await self._pipeline.process(job.document_id, job.workspace_id)
        except asyncio.CancelledError:
            # Apagado forzado: sin esto el job quedaría `running` para siempre.
            await self._jobs.release(job.id)
            raise
        except Exception as exc:
            error_msg = str(exc) or exc.__class__.__name__
            terminal = await self._jobs.fail(
                job.id,
                workspace_id=job.workspace_id,
                document_id=job.document_id,
                error=error_msg,
                attempts=job.attempts,
                max_attempts=self._max_attempts,
                base_backoff_s=self._base_backoff_s,
            )
            if terminal:
                logger.error(
                    "Job de ingesta %s agotó %s intentos para documento %s: %s",
                    job.id,
                    job.attempts,
                    job.document_id,
                    error_msg,
                )
            else:
                logger.warning(
                    "Job de ingesta %s falló en intento %s/%s (reprogramado): %s",
                    job.id,
                    job.attempts,
                    self._max_attempts,
                    error_msg,
                )
        else:
            await self._jobs.complete(job.id)

        return True

    async def run_forever(self, stop: asyncio.Event) -> None:
        """Ejecuta el loop del worker en segundo plano hasta que se active el evento stop."""
        while not stop.is_set():
            try:
                if await self.run_once():
                    continue
            except Exception:
                # Una caída momentánea de la DB no debe terminar el worker del proceso.
                logger.exception("Falló el ciclo del worker de ingesta")
            try:
                await asyncio.wait_for(stop.wait(), timeout=self._poll_interval_s)
            except TimeoutError:
                continue

    async def run_until_idle(self, timeout_s: float) -> None:
        """Procesa todos los jobs pendientes (incluidos reintentos) hasta vaciar la cola."""
        async with asyncio.timeout(timeout_s):
            while True:
                while await self.run_once():
                    pass

                if await self._jobs.count_active() == 0:
                    return

                await asyncio.sleep(min(self._poll_interval_s, 0.1))
