"""Gestión de pools de conexiones asíncronas para los roles app_api y app_worker."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pgvector.psycopg import register_vector_async
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from copiloto.settings import Settings

AsyncPool = AsyncConnectionPool[AsyncConnection[Any]]


async def _configure_connection(conn: AsyncConnection[Any]) -> None:
    """Registra el adaptador de pgvector y limpia la transacción implícita."""
    await register_vector_async(conn)
    await conn.commit()


def create_pool(
    dsn: str,
    *,
    name: str,
    min_size: int = 1,
    max_size: int = 10,
) -> AsyncPool:
    """Construye un pool asíncrono cerrado listo para abrirse en el ciclo de vida de la app."""
    return AsyncConnectionPool(
        conninfo=dsn,
        name=name,
        min_size=min_size,
        max_size=max_size,
        open=False,
        configure=_configure_connection,
    )


@dataclass(slots=True)
class DatabasePools:
    """Agrupa los pools de privilegios mínimos del API (app_api) y del worker (app_worker)."""

    api: AsyncPool
    worker: AsyncPool

    @classmethod
    def from_settings(cls, settings: Settings, *, test: bool = False) -> DatabasePools:
        """Crea ambos pools a partir de la configuración provista."""
        return cls(
            api=create_pool(settings.dsn("api", test=test), name="copiloto-api"),
            worker=create_pool(settings.dsn("worker", test=test), name="copiloto-worker"),
        )

    async def open(self) -> None:
        """Abre los pools de forma asíncrona."""
        await self.api.open()
        await self.worker.open()

    async def close(self) -> None:
        """Cierra ordenadamente ambos pools."""
        await self.worker.close()
        await self.api.close()
