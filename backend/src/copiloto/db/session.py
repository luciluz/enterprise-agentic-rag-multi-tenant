"""Sesiones transaccionales con inyección de contexto multi-tenant y RBAC para PostgreSQL RLS."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from psycopg import AsyncConnection

from copiloto.db.pool import AsyncPool
from copiloto.domain.context import TenantScope


@asynccontextmanager
async def scoped(pool: AsyncPool, scope: TenantScope) -> AsyncIterator[AsyncConnection[Any]]:
    """Abre una transacción con el contexto de tenant/rol que lee RLS (equivale a SET LOCAL)."""
    async with pool.connection() as conn, conn.transaction():
        await conn.execute(
            "SELECT set_config('app.workspace_id', %s, true), set_config('app.role', %s, true)",
            (str(scope.workspace_id), scope.role or ""),
        )
        yield conn
    # Al cerrarse la transacción el setting desaparece; la conexión vuelve limpia al pool.
