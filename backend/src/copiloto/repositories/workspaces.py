"""Repositorio de workspaces y roles configurados por tenant."""

from __future__ import annotations

from uuid import UUID

from copiloto.db.pool import AsyncPool
from copiloto.domain.models import RoleRecord, WorkspaceRecord


class WorkspaceRepository:
    """Consultas sobre el catálogo de workspaces y sus roles."""

    def __init__(self, pool: AsyncPool) -> None:
        self._pool = pool

    async def get_by_slug(self, slug: str) -> WorkspaceRecord | None:
        """Busca un workspace por su slug único."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                """
                SELECT id, slug, name, description, industry, accent_color, is_demo
                FROM workspaces
                WHERE slug = %s
                """,
                (slug,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return WorkspaceRecord(
            id=row[0],
            slug=str(row[1]),
            name=str(row[2]),
            description=str(row[3]),
            industry=str(row[4]),
            accent_color=str(row[5]),
            is_demo=bool(row[6]),
        )

    async def get_by_id(self, workspace_id: UUID) -> WorkspaceRecord | None:
        """Busca un workspace por su UUID."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                """
                SELECT id, slug, name, description, industry, accent_color, is_demo
                FROM workspaces
                WHERE id = %s
                """,
                (workspace_id,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return WorkspaceRecord(
            id=row[0],
            slug=str(row[1]),
            name=str(row[2]),
            description=str(row[3]),
            industry=str(row[4]),
            accent_color=str(row[5]),
            is_demo=bool(row[6]),
        )

    async def list_roles(self, workspace_id: UUID) -> list[RoleRecord]:
        """Devuelve todos los roles de un workspace ordenados por rank."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                """
                SELECT workspace_id, key, label, rank, can_manage_kb, color
                FROM workspace_roles
                WHERE workspace_id = %s
                ORDER BY rank ASC, key ASC
                """,
                (workspace_id,),
            )
            rows = await cur.fetchall()
        return [
            RoleRecord(
                workspace_id=row[0],
                key=str(row[1]),
                label=str(row[2]),
                rank=int(row[3]),
                can_manage_kb=bool(row[4]),
                color=str(row[5]),
            )
            for row in rows
        ]
