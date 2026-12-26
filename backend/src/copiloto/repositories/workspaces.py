"""Repositorio de workspaces y roles configurados por tenant."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from copiloto.db.pool import AsyncPool
from copiloto.domain.errors import DuplicateWorkspaceError
from copiloto.domain.models import RoleRecord, WorkspaceRecord


class WorkspaceRepository:
    """Consultas sobre el catálogo de workspaces y sus roles."""

    def __init__(self, pool: AsyncPool) -> None:
        self._pool = pool

    async def create(
        self,
        *,
        slug: str,
        name: str,
        description: str,
        industry: str,
        accent_color: str,
        suggested_questions: Sequence[dict[str, str]],
        roles: Sequence[tuple[str, str, int, bool, str]],
        is_demo: bool,
    ) -> WorkspaceRecord:
        """Inserta un workspace y sus roles (key, label, rank, can_manage_kb, color) juntos."""
        try:
            async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO workspaces (
                      slug, name, description, industry, accent_color,
                      suggested_questions, is_demo
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        slug,
                        name,
                        description,
                        industry,
                        accent_color,
                        Jsonb(list(suggested_questions)),
                        is_demo,
                    ),
                )
                row = await cur.fetchone()
                assert row is not None
                workspace_id: UUID = row[0]
                await cur.executemany(
                    """
                    INSERT INTO workspace_roles (
                      workspace_id, key, label, rank, can_manage_kb, color
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    [(workspace_id, *role) for role in roles],
                )
        except psycopg.errors.UniqueViolation as exc:
            raise DuplicateWorkspaceError(f"Ya existe el workspace '{slug}'.") from exc

        return WorkspaceRecord(
            id=workspace_id,
            slug=slug,
            name=name,
            description=description,
            industry=industry,
            accent_color=accent_color,
            is_demo=is_demo,
        )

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
