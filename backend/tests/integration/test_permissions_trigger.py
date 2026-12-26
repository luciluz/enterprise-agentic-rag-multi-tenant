"""Tests de integración para el trigger sync_chunk_permissions ejecutado como app_api."""

from __future__ import annotations

from uuid import UUID

import psycopg
import pytest

from copiloto.db.pool import AsyncPool
from copiloto.db.session import scoped
from copiloto.domain.context import TenantScope
from copiloto.settings import Settings

pytestmark = pytest.mark.integration


async def test_update_document_permissions_as_app_api_propagates_to_chunks(
    test_settings: Settings,
    api_pool: AsyncPool,
    worker_pool: AsyncPool,
) -> None:
    """Al actualizar allowed_roles y category como app_api, los chunks se sincronizan."""
    async with (
        await psycopg.AsyncConnection.connect(test_settings.dsn("owner", test=True)) as owner_conn,
        owner_conn.transaction(),
        owner_conn.cursor() as cur,
    ):
        await cur.execute(
            "INSERT INTO workspaces (slug, name) VALUES ('dist-test', 'Dist Test') RETURNING id"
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

    # app_api (como direccion) crea el documento visible para todos los roles
    async with scoped(api_pool, TenantScope(ws_id, "direccion")) as conn, conn.cursor() as cur:
        await cur.execute(
            """
            INSERT INTO documents (
              workspace_id, slug, title, category, allowed_roles,
              source_filename, mime_type, file_sha256, storage_path, status
            ) VALUES (
              %s, 'pol-credito', 'Política de Crédito', 'comercial',
              ARRAY['vendedor', 'supervisor', 'direccion'],
              'credito.pdf', 'application/pdf', 'sha-cred', '/tmp/cred.pdf', 'ready'
            ) RETURNING id
            """,
            (ws_id,),
        )
        row = await cur.fetchone()
        assert row is not None
        doc_id: UUID = row[0]

    # app_worker inserta dos chunks con los permisos iniciales del documento
    async with scoped(worker_pool, TenantScope(ws_id, role=None)) as conn:
        for idx in range(2):
            await conn.execute(
                """
                INSERT INTO chunks (
                  workspace_id, document_id, chunk_index, section_title, content,
                  char_start, char_end, token_estimate, allowed_roles, category
                ) VALUES (
                  %s, %s, %s, 'Límites', 'Fragmento de prueba',
                  0, 19, 5, ARRAY['vendedor', 'supervisor', 'direccion'], 'comercial'
                )
                """,
                (ws_id, doc_id, idx),
            )

    # Inicialmente vendedor ve los 2 chunks
    async with scoped(api_pool, TenantScope(ws_id, "vendedor")) as conn, conn.cursor() as cur:
        await cur.execute("SELECT count(*) FROM chunks WHERE document_id = %s", (doc_id,))
        assert await cur.fetchone() == (2,)

    # app_api (como direccion) restringe el documento a supervisor y direccion, y cambia category
    async with scoped(api_pool, TenantScope(ws_id, "direccion")) as conn:
        await conn.execute(
            """
            UPDATE documents
            SET allowed_roles = ARRAY['supervisor', 'direccion'],
                category = 'finanzas'
            WHERE id = %s
            """,
            (doc_id,),
        )

    # Vendedor pierde acceso inmediatamente tanto al documento como a sus chunks
    async with scoped(api_pool, TenantScope(ws_id, "vendedor")) as conn, conn.cursor() as cur:
        await cur.execute("SELECT count(*) FROM documents WHERE id = %s", (doc_id,))
        assert await cur.fetchone() == (0,)

        await cur.execute("SELECT count(*) FROM chunks WHERE document_id = %s", (doc_id,))
        assert await cur.fetchone() == (0,)

    # Supervisor conserva acceso y observa los metadatos denormalizados actualizados en chunks
    async with scoped(api_pool, TenantScope(ws_id, "supervisor")) as conn, conn.cursor() as cur:
        await cur.execute(
            "SELECT allowed_roles, category FROM chunks "
            "WHERE document_id = %s ORDER BY chunk_index",
            (doc_id,),
        )
        rows = await cur.fetchall()
        assert rows == [
            (["supervisor", "direccion"], "finanzas"),
            (["supervisor", "direccion"], "finanzas"),
        ]

    # Además verificamos que DELETE en documents como app_api borra los chunks en cascada
    async with scoped(api_pool, TenantScope(ws_id, "direccion")) as conn:
        await conn.execute("DELETE FROM documents WHERE id = %s", (doc_id,))

    async with scoped(worker_pool, TenantScope(ws_id, role=None)) as conn, conn.cursor() as cur:
        await cur.execute("SELECT count(*) FROM chunks WHERE document_id = %s", (doc_id,))
        assert await cur.fetchone() == (0,)
