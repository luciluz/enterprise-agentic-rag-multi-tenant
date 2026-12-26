"""Repositorio de workspaces y roles configurados por tenant."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, LiteralString
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from copiloto.db.pool import AsyncPool
from copiloto.domain.errors import DuplicateWorkspaceError
from copiloto.domain.models import RoleRecord, WorkspaceRecord

_WORKSPACE_COLUMNS = (
    "id, slug, name, description, industry, accent_color, is_demo, suggested_questions"
)
_ROLE_COLUMNS = "workspace_id, key, label, rank, can_manage_kb, color"


def _row_to_workspace(row: tuple[Any, ...]) -> WorkspaceRecord:
    return WorkspaceRecord(
        id=row[0],
        slug=str(row[1]),
        name=str(row[2]),
        description=str(row[3]),
        industry=str(row[4]),
        accent_color=str(row[5]),
        is_demo=bool(row[6]),
        suggested_questions=list(row[7]),
    )


def _row_to_role(row: tuple[Any, ...]) -> RoleRecord:
    return RoleRecord(
        workspace_id=row[0],
        key=str(row[1]),
        label=str(row[2]),
        rank=int(row[3]),
        can_manage_kb=bool(row[4]),
        color=str(row[5]),
    )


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
            suggested_questions=list(suggested_questions),
        )

    async def list_all(self) -> list[tuple[WorkspaceRecord, list[RoleRecord]]]:
        """Lista el catálogo completo con los roles de cada workspace."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                f"SELECT {_WORKSPACE_COLUMNS} FROM workspaces ORDER BY is_demo DESC, name, id"
            )
            workspaces = [_row_to_workspace(row) for row in await cur.fetchall()]
            await cur.execute(
                f"SELECT {_ROLE_COLUMNS} FROM workspace_roles ORDER BY rank ASC, key ASC"
            )
            roles: dict[UUID, list[RoleRecord]] = {}
            for row in await cur.fetchall():
                roles.setdefault(row[0], []).append(_row_to_role(row))
        return [(ws, roles.get(ws.id, [])) for ws in workspaces]

    async def get_by_slug(self, slug: str) -> WorkspaceRecord | None:
        """Busca un workspace por su slug único."""
        return await self._get("slug = %s", slug)

    async def get_by_id(self, workspace_id: UUID) -> WorkspaceRecord | None:
        """Busca un workspace por su UUID."""
        return await self._get("id = %s", workspace_id)

    async def _get(self, condition: LiteralString, value: str | UUID) -> WorkspaceRecord | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                f"SELECT {_WORKSPACE_COLUMNS} FROM workspaces WHERE {condition}", (value,)
            )
            row = await cur.fetchone()
        return _row_to_workspace(row) if row is not None else None

    async def list_roles(self, workspace_id: UUID) -> list[RoleRecord]:
        """Devuelve todos los roles de un workspace ordenados por rank."""
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                f"""
                SELECT {_ROLE_COLUMNS}
                FROM workspace_roles
                WHERE workspace_id = %s
                ORDER BY rank ASC, key ASC
                """,
                (workspace_id,),
            )
            return [_row_to_role(row) for row in await cur.fetchall()]
