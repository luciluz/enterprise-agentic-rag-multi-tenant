"""Tests de integración para ChunkRepository.neighbors y ChunkRepository.section."""

from __future__ import annotations

from uuid import UUID

import psycopg
import pytest

from copiloto.db.pool import AsyncPool
from copiloto.domain.context import TenantScope
from copiloto.repositories.chunks import ChunkRepository
from copiloto.settings import Settings

pytestmark = pytest.mark.integration


async def _seed_context_documents(settings: Settings) -> tuple[UUID, UUID, list[int], int, int]:
    """Inserta un documento con 5 chunks en 2 secciones, otro restringido y otro en tenant B."""
    async with (
        await psycopg.AsyncConnection.connect(settings.dsn("owner", test=True)) as conn,
        conn.transaction(),
        conn.cursor() as cur,
    ):
        await cur.execute(
            "INSERT INTO workspaces (slug, name) VALUES ('ctx-a', 'Ctx A') RETURNING id"
        )
        row = await cur.fetchone()
        assert row is not None
        ws_a: UUID = row[0]

        await cur.execute(
            "INSERT INTO workspaces (slug, name) VALUES ('ctx-b', 'Ctx B') RETURNING id"
        )
        row = await cur.fetchone()
        assert row is not None
        ws_b: UUID = row[0]

        await cur.execute(
            """
            INSERT INTO workspace_roles (workspace_id, key, label, rank, can_manage_kb)
            VALUES
              (%s, 'vendedor', 'Vendedor', 1, false),
              (%s, 'direccion', 'Dirección', 2, true),
              (%s, 'vendedor', 'Vendedor', 1, false)
            """,
            (ws_a, ws_a, ws_b),
        )

        # Documento principal en A con 5 chunks y dos secciones (1.1 y 1.2)
        await cur.execute(
            """
            INSERT INTO documents (
              workspace_id, slug, title, category, allowed_roles,
              source_filename, mime_type, file_sha256, storage_path, status
            ) VALUES (
              %s, 'manual-op', 'Manual Operativo', 'logistica', ARRAY['vendedor', 'direccion'],
              'op.md', 'text/markdown', 'sha-op', '/tmp/op.md', 'ready'
            ) RETURNING id
            """,
            (ws_a,),
        )
        row = await cur.fetchone()
        assert row is not None
        doc_main: UUID = row[0]

        # Segundo documento público en A para confirmar que neighbors no cruza de documento
        await cur.execute(
            """
            INSERT INTO documents (
              workspace_id, slug, title, category, allowed_roles,
              source_filename, mime_type, file_sha256, storage_path, status
            ) VALUES (
              %s, 'otro-doc', 'Otro Documento', 'logistica', ARRAY['vendedor', 'direccion'],
              'otro.md', 'text/markdown', 'sha-otro', '/tmp/otro.md', 'ready'
            ) RETURNING id
            """,
            (ws_a,),
        )
        row = await cur.fetchone()
        assert row is not None
        doc_other: UUID = row[0]

        # Documento restringido en A
        await cur.execute(
            """
            INSERT INTO documents (
              workspace_id, slug, title, category, allowed_roles,
              source_filename, mime_type, file_sha256, storage_path, status
            ) VALUES (
              %s, 'solo-dir', 'Solo Dirección', 'direccion', ARRAY['direccion'],
              'dir.md', 'text/markdown', 'sha-dir', '/tmp/dir.md', 'ready'
            ) RETURNING id
            """,
            (ws_a,),
        )
        row = await cur.fetchone()
        assert row is not None
        doc_restricted: UUID = row[0]

        # Documento en tenant B
        await cur.execute(
            """
            INSERT INTO documents (
              workspace_id, slug, title, category, allowed_roles,
              source_filename, mime_type, file_sha256, storage_path, status
            ) VALUES (
              %s, 'doc-b', 'Doc B', 'logistica', ARRAY['vendedor'],
              'b.md', 'text/markdown', 'sha-b', '/tmp/b.md', 'ready'
            ) RETURNING id
            """,
            (ws_b,),
        )
        row = await cur.fetchone()
        assert row is not None
        doc_b: UUID = row[0]

        main_specs = [
            (0, ["1. Logística", "1.1 Zonas"], "1.1 Zonas", "Parte 0 de zonas"),
            (1, ["1. Logística", "1.1 Zonas"], "1.1 Zonas", "Parte 1 de zonas"),
            (
                2,
                ["1. Logística", "1.1 Zonas", "1.1.1 Feriados"],
                "1.1.1 Feriados",
                "Subsección feriados dentro de 1.1",
            ),
            (3, ["1. Logística", "1.2 Devoluciones"], "1.2 Devoluciones", "Parte 0 devoluciones"),
            (4, ["1. Logística", "1.2 Devoluciones"], "1.2 Devoluciones", "Parte 1 devoluciones"),
        ]
        main_ids: list[int] = []
        for idx, spath, stitle, text in main_specs:
            await cur.execute(
                """
                INSERT INTO chunks (
                  workspace_id, document_id, chunk_index, section_path, section_title,
                  content, char_start, char_end, token_estimate, allowed_roles, category
                ) VALUES (
                  %s, %s, %s, %s, %s,
                  %s, 0, 20, 6, ARRAY['vendedor', 'direccion'], 'logistica'
                ) RETURNING id
                """,
                (ws_a, doc_main, idx, spath, stitle, text),
            )
            crow = await cur.fetchone()
            assert crow is not None
            main_ids.append(int(crow[0]))

        # Chunk en otro-doc con chunk_index=0
        await cur.execute(
            """
            INSERT INTO chunks (
              workspace_id, document_id, chunk_index, section_path, section_title,
              content, char_start, char_end, token_estimate, allowed_roles, category
            ) VALUES (
              %s, %s, 0, ARRAY['Otro'], 'Otro',
              'Contenido de otro documento', 0, 27, 7, ARRAY['vendedor', 'direccion'], 'logistica'
            )
            """,
            (ws_a, doc_other),
        )

        # Chunk restringido en A
        await cur.execute(
            """
            INSERT INTO chunks (
              workspace_id, document_id, chunk_index, section_path, section_title,
              content, char_start, char_end, token_estimate, allowed_roles, category
            ) VALUES (
              %s, %s, 0, ARRAY['Confidencial'], 'Confidencial',
              'CANARIO-RESTRINGIDO', 0, 19, 5, ARRAY['direccion'], 'direccion'
            ) RETURNING id
            """,
            (ws_a, doc_restricted),
        )
        crow = await cur.fetchone()
        assert crow is not None
        restricted_chunk_id = int(crow[0])

        # Chunk de tenant B
        await cur.execute(
            """
            INSERT INTO chunks (
              workspace_id, document_id, chunk_index, section_path, section_title,
              content, char_start, char_end, token_estimate, allowed_roles, category
            ) VALUES (
              %s, %s, 0, ARRAY['Tenant B'], 'Tenant B',
              'Contenido privado de B', 0, 22, 6, ARRAY['vendedor'], 'logistica'
            ) RETURNING id
            """,
            (ws_b, doc_b),
        )
        crow = await cur.fetchone()
        assert crow is not None
        tenant_b_chunk_id = int(crow[0])

    return ws_a, ws_b, main_ids, restricted_chunk_id, tenant_b_chunk_id


async def test_neighbors_stay_within_document_section_respects_path_and_blocks_unauthorized(
    test_settings: Settings,
    api_pool: AsyncPool,
) -> None:
    """Vecinos quedan dentro del documento, sección respeta section_path y ajenos dan []."""
    ws_a, _ws_b, main_ids, restricted_id, tenant_b_id = await _seed_context_documents(test_settings)
    repo = ChunkRepository(api_pool)
    scope_vendedor = TenantScope(ws_a, "vendedor")

    # 1) Vecinos en el borde inicial (index 0, before=2, after=1) solo trae [0, 1] de manual-op
    edge_neighbors = await repo.neighbors(scope_vendedor, main_ids[0], before=2, after=1)
    assert [c.chunk_id for c in edge_neighbors] == [main_ids[0], main_ids[1]]
    assert all(c.document_slug == "manual-op" for c in edge_neighbors)

    # Vecinos alrededor del chunk central (index 2, before=1, after=2) -> [1, 2, 3, 4]
    mid_neighbors = await repo.neighbors(scope_vendedor, main_ids[2], before=1, after=2)
    assert [c.chunk_id for c in mid_neighbors] == [
        main_ids[1],
        main_ids[2],
        main_ids[3],
        main_ids[4],
    ]

    # 2) Sección completa de main_ids[1] (['1. Logística', '1.1 Zonas']) incluye su subsección 1.1.1
    #    pero excluye 1.2 Devoluciones
    sec_1_1 = await repo.section(scope_vendedor, main_ids[1], max_chunks=8)
    assert [c.chunk_id for c in sec_1_1] == [main_ids[0], main_ids[1], main_ids[2]]

    sec_1_2 = await repo.section(scope_vendedor, main_ids[4], max_chunks=8)
    assert [c.chunk_id for c in sec_1_2] == [main_ids[3], main_ids[4]]

    # 3) Un chunk_id restringido o de otro tenant devuelve lista vacía sin revelar existencia
    assert await repo.neighbors(scope_vendedor, restricted_id, before=1, after=1) == []
    assert await repo.section(scope_vendedor, restricted_id) == []
    assert await repo.neighbors(scope_vendedor, tenant_b_id, before=1, after=1) == []
    assert await repo.section(scope_vendedor, tenant_b_id) == []
