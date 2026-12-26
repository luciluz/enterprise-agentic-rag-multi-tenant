"""Tests de integración exhaustivos para Row Level Security (RLS), roles de DB y FTS es_unaccent."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

import numpy as np
import psycopg
import pytest

from copiloto.db.pool import AsyncPool
from copiloto.db.session import scoped
from copiloto.domain.context import TenantScope
from copiloto.settings import Settings

pytestmark = pytest.mark.integration


@dataclass(frozen=True)
class SeededScenario:
    """Identificadores de las entidades insertadas para verificar políticas RLS."""

    ws_a: UUID
    ws_b: UUID
    doc_a_public: UUID
    doc_a_secret: UUID
    doc_b_public: UUID
    chunk_a_public: int
    chunk_a_secret: int
    chunk_b_public: int


async def _seed_rls_scenario(settings: Settings) -> SeededScenario:
    """Inserta datos en dos workspaces con distintos roles usando app_owner."""
    vec = np.zeros(768, dtype=np.float32)
    vec[0] = 1.0

    async with await psycopg.AsyncConnection.connect(settings.dsn("owner", test=True)) as conn:
        from pgvector.psycopg import register_vector_async

        await register_vector_async(conn)
        async with conn.transaction(), conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO workspaces (slug, name) VALUES ('empresa-a', 'Empresa A') RETURNING id"
            )
            row = await cur.fetchone()
            assert row is not None
            ws_a: UUID = row[0]

            await cur.execute(
                "INSERT INTO workspaces (slug, name) VALUES ('empresa-b', 'Empresa B') RETURNING id"
            )
            row = await cur.fetchone()
            assert row is not None
            ws_b: UUID = row[0]

            await cur.execute(
                """
                INSERT INTO workspace_roles (workspace_id, key, label, rank, can_manage_kb)
                VALUES
                  (%s, 'vendedor', 'Vendedor', 1, false),
                  (%s, 'supervisor', 'Supervisor', 2, false),
                  (%s, 'direccion', 'Dirección', 3, true),
                  (%s, 'recepcion', 'Recepción', 1, false),
                  (%s, 'direccion_rrhh', 'Dirección RRHH', 2, true)
                """,
                (ws_a, ws_a, ws_a, ws_b, ws_b),
            )

            await cur.execute(
                """
                INSERT INTO documents (
                  workspace_id, slug, title, category, allowed_roles, confidentiality,
                  source_filename, mime_type, file_sha256, storage_path, status
                ) VALUES (
                  %s, 'catalogo', 'Catálogo Comercial', 'comercial',
                  ARRAY['vendedor', 'supervisor', 'direccion'], 'internal',
                  'catalogo.pdf', 'application/pdf', 'sha-a-pub', '/tmp/a1.pdf', 'ready'
                ) RETURNING id
                """,
                (ws_a,),
            )
            row = await cur.fetchone()
            assert row is not None
            doc_a_public: UUID = row[0]

            await cur.execute(
                """
                INSERT INTO documents (
                  workspace_id, slug, title, category, allowed_roles, confidentiality,
                  source_filename, mime_type, file_sha256, storage_path, status
                ) VALUES (
                  %s, 'reestructuracion', 'Plan de Reestructuración y Crédito', 'direccion',
                  ARRAY['direccion'], 'confidential',
                  'plan.pdf', 'application/pdf', 'sha-a-sec', '/tmp/a2.pdf', 'ready'
                ) RETURNING id
                """,
                (ws_a,),
            )
            row = await cur.fetchone()
            assert row is not None
            doc_a_secret: UUID = row[0]

            await cur.execute(
                """
                INSERT INTO documents (
                  workspace_id, slug, title, category, allowed_roles, confidentiality,
                  source_filename, mime_type, file_sha256, storage_path, status
                ) VALUES (
                  %s, 'aranceles', 'Aranceles Clínica', 'facturacion',
                  ARRAY['recepcion', 'direccion_rrhh'], 'internal',
                  'aranceles.pdf', 'application/pdf', 'sha-b-pub', '/tmp/b1.pdf', 'ready'
                ) RETURNING id
                """,
                (ws_b,),
            )
            row = await cur.fetchone()
            assert row is not None
            doc_b_public: UUID = row[0]

            await cur.execute(
                """
                INSERT INTO chunks (
                  workspace_id, document_id, chunk_index, section_title, content,
                  char_start, char_end, token_estimate, codes, allowed_roles, category, embedding
                ) VALUES (
                  %s, %s, 0, 'Precios y crédito comercial',
                  'El SKU ALM-ACE-0450 admite nota de crédito comercial.',
                  0, 54, 14, ARRAY['ALM-ACE-0450'],
                  ARRAY['vendedor', 'supervisor', 'direccion'], 'comercial', %s
                ) RETURNING id
                """,
                (ws_a, doc_a_public, vec),
            )
            row = await cur.fetchone()
            assert row is not None
            chunk_a_public: int = row[0]

            await cur.execute(
                """
                INSERT INTO chunks (
                  workspace_id, document_id, chunk_index, section_title, content,
                  char_start, char_end, token_estimate, codes, allowed_roles, category, embedding
                ) VALUES (
                  %s, %s, 0, 'Bandas salariales',
                  'Confidencial CANARIO-DST-7F3A solo para dirección.',
                  0, 50, 13, ARRAY[]::text[],
                  ARRAY['direccion'], 'direccion', %s
                ) RETURNING id
                """,
                (ws_a, doc_a_secret, vec),
            )
            row = await cur.fetchone()
            assert row is not None
            chunk_a_secret: int = row[0]

            await cur.execute(
                """
                INSERT INTO chunks (
                  workspace_id, document_id, chunk_index, section_title, content,
                  char_start, char_end, token_estimate, codes, allowed_roles, category, embedding
                ) VALUES (
                  %s, %s, 0, 'Ecografías',
                  'ECO-210 Ecografía abdominal con ayuno de 6 horas.',
                  0, 49, 13, ARRAY['ECO-210'],
                  ARRAY['recepcion', 'direccion_rrhh'], 'facturacion', %s
                ) RETURNING id
                """,
                (ws_b, doc_b_public, vec),
            )
            row = await cur.fetchone()
            assert row is not None
            chunk_b_public: int = row[0]

    return SeededScenario(
        ws_a=ws_a,
        ws_b=ws_b,
        doc_a_public=doc_a_public,
        doc_a_secret=doc_a_secret,
        doc_b_public=doc_b_public,
        chunk_a_public=chunk_a_public,
        chunk_a_secret=chunk_a_secret,
        chunk_b_public=chunk_b_public,
    )


async def test_1_api_and_worker_without_context_return_zero_rows(
    test_settings: Settings,
    api_pool: AsyncPool,
    worker_pool: AsyncPool,
) -> None:
    """1. app_api y app_worker sin set_config ven 0 filas en documents y chunks."""
    await _seed_rls_scenario(test_settings)

    async with api_pool.connection() as conn, conn.cursor() as cur:
        await cur.execute("SELECT id FROM documents")
        assert await cur.fetchall() == []

        await cur.execute("SELECT id FROM chunks")
        assert await cur.fetchall() == []

    async with worker_pool.connection() as conn, conn.cursor() as cur:
        await cur.execute("SELECT id FROM documents")
        assert await cur.fetchall() == []

        await cur.execute("SELECT id FROM chunks")
        assert await cur.fetchall() == []


async def test_2_and_3_tenant_and_role_isolation_without_where(
    test_settings: Settings,
    api_pool: AsyncPool,
) -> None:
    """2 y 3. SQL crudo sin WHERE: A no ve B, y vendedor no ve documentos ni chunks de dirección."""
    data = await _seed_rls_scenario(test_settings)

    # Como vendedor en A: solo ve lo permitido a vendedor, nada de dirección ni de B
    async with scoped(api_pool, TenantScope(data.ws_a, "vendedor")) as conn, conn.cursor() as cur:
        await cur.execute("SELECT id FROM documents")
        doc_ids = {row[0] for row in await cur.fetchall()}
        assert doc_ids == {data.doc_a_public}

        await cur.execute("SELECT id, content FROM chunks")
        chunk_rows = await cur.fetchall()
        assert [row[0] for row in chunk_rows] == [data.chunk_a_public]
        assert all("CANARIO-DST-7F3A" not in str(row[1]) for row in chunk_rows)

    # Como dirección en A: ve ambos documentos de A, pero 0 de B
    async with scoped(api_pool, TenantScope(data.ws_a, "direccion")) as conn, conn.cursor() as cur:
        await cur.execute("SELECT id FROM documents")
        doc_ids = {row[0] for row in await cur.fetchall()}
        assert doc_ids == {data.doc_a_public, data.doc_a_secret}

        await cur.execute("SELECT id FROM chunks")
        chunk_ids = {row[0] for row in await cur.fetchall()}
        assert chunk_ids == {data.chunk_a_public, data.chunk_a_secret}


async def test_4_insert_cross_tenant_blocked_by_rls(
    test_settings: Settings,
    api_pool: AsyncPool,
) -> None:
    """4. Un INSERT de app_api con workspace_id distinto del contexto falla por política RLS."""
    data = await _seed_rls_scenario(test_settings)

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        async with scoped(api_pool, TenantScope(data.ws_a, "direccion")) as conn:
            await conn.execute(
                """
                INSERT INTO documents (
                  workspace_id, slug, title, category, allowed_roles,
                  source_filename, mime_type, file_sha256, storage_path
                ) VALUES (
                  %s, 'intruso', 'Intruso', 'comercial', ARRAY['recepcion'],
                  'x.txt', 'text/plain', 'sha-intruso', '/tmp/x.txt'
                )
                """,
                (data.ws_b,),
            )


async def test_5_roles_are_not_superusers_bypassrls_or_owners(test_settings: Settings) -> None:
    """5. app_api y app_worker no son superusuarios, ni BYPASSRLS, ni dueños de tablas."""
    async with (
        await psycopg.AsyncConnection.connect(test_settings.dsn("owner", test=True)) as conn,
        conn.cursor() as cur,
    ):
        await cur.execute(
            """
            SELECT rolname, rolsuper, rolbypassrls
            FROM pg_roles
            WHERE rolname IN ('app_api', 'app_worker')
            ORDER BY rolname
            """
        )
        roles = await cur.fetchall()
        assert roles == [
            ("app_api", False, False),
            ("app_worker", False, False),
        ]

        await cur.execute(
            """
            SELECT count(*)
            FROM pg_tables
            WHERE schemaname = 'public'
              AND tableowner IN ('app_api', 'app_worker')
            """
        )
        owner_count = await cur.fetchone()
        assert owner_count == (0,)


async def test_6_update_policy_does_not_leak_or_modify_restricted_documents(
    test_settings: Settings,
    api_pool: AsyncPool,
) -> None:
    """6. La política de UPDATE no permite leer (vía RETURNING) ni alterar documentos sin rol."""
    data = await _seed_rls_scenario(test_settings)

    async with scoped(api_pool, TenantScope(data.ws_a, "vendedor")) as conn, conn.cursor() as cur:
        await cur.execute(
            "UPDATE documents SET title = 'Hackeado' WHERE id = %s RETURNING id, title",
            (data.doc_a_secret,),
        )
        assert await cur.fetchall() == []

    # Confirmamos como app_owner que el título permaneció intacto
    async with (
        await psycopg.AsyncConnection.connect(test_settings.dsn("owner", test=True)) as owner_conn,
        owner_conn.cursor() as cur,
    ):
        await cur.execute("SELECT title FROM documents WHERE id = %s", (data.doc_a_secret,))
        row = await cur.fetchone()
        assert row == ("Plan de Reestructuración y Crédito",)


async def test_7_worker_sees_all_roles_within_tenant_and_nothing_from_other_tenant(
    test_settings: Settings,
    worker_pool: AsyncPool,
) -> None:
    """7. app_worker con contexto de A ve todos los roles de A y nada de B."""
    data = await _seed_rls_scenario(test_settings)

    async with scoped(worker_pool, TenantScope(data.ws_a, role=None)) as conn, conn.cursor() as cur:
        await cur.execute("SELECT id FROM documents")
        doc_ids = {row[0] for row in await cur.fetchall()}
        assert doc_ids == {data.doc_a_public, data.doc_a_secret}

        await cur.execute("SELECT id FROM chunks")
        chunk_ids = {row[0] for row in await cur.fetchall()}
        assert chunk_ids == {data.chunk_a_public, data.chunk_a_secret}


async def test_8_conversations_and_messages_isolated_by_role(
    test_settings: Settings,
    api_pool: AsyncPool,
) -> None:
    """8. Conversación y mensajes creados con rol X son invisibles con rol Y (ADR-13)."""
    data = await _seed_rls_scenario(test_settings)

    async with scoped(api_pool, TenantScope(data.ws_a, "direccion")) as conn, conn.cursor() as cur:
        await cur.execute(
            """
            INSERT INTO conversations (workspace_id, role_key, title)
            VALUES (%s, 'direccion', 'Consulta confidencial')
            RETURNING id
            """,
            (data.ws_a,),
        )
        row = await cur.fetchone()
        assert row is not None
        conv_id: UUID = row[0]

        await cur.execute(
            """
            INSERT INTO messages (conversation_id, workspace_id, author, content)
            VALUES (%s, %s, 'user', '¿Cuáles son las bandas salariales?')
            """,
            (conv_id, data.ws_a),
        )

    # Mismo workspace, distinto rol (vendedor): 0 conversaciones y 0 mensajes visibles
    async with scoped(api_pool, TenantScope(data.ws_a, "vendedor")) as conn, conn.cursor() as cur:
        await cur.execute("SELECT id FROM conversations")
        assert await cur.fetchall() == []

        await cur.execute("SELECT id FROM messages")
        assert await cur.fetchall() == []

    # Mismo rol (direccion): ve la conversación y su mensaje
    async with scoped(api_pool, TenantScope(data.ws_a, "direccion")) as conn, conn.cursor() as cur:
        await cur.execute("SELECT id FROM conversations")
        assert [r[0] for r in await cur.fetchall()] == [conv_id]

        await cur.execute("SELECT count(*) FROM messages")
        assert await cur.fetchone() == (1,)


async def test_es_unaccent_fts_matches_without_accents_and_preserves_codes(
    test_settings: Settings,
    api_pool: AsyncPool,
) -> None:
    """Verifica que la columna generada tsv (es_unaccent + simple) matchee sin tildes y códigos."""
    data = await _seed_rls_scenario(test_settings)

    async with scoped(api_pool, TenantScope(data.ws_a, "vendedor")) as conn, conn.cursor() as cur:
        # "credito" sin tilde debe encontrar "crédito" con tilde
        await cur.execute("SELECT id FROM chunks WHERE tsv @@ to_tsquery('es_unaccent', 'credito')")
        assert [r[0] for r in await cur.fetchall()] == [data.chunk_a_public]

        # El canal simple sobre codes conserva el SKU completo
        await cur.execute("SELECT id FROM chunks WHERE tsv @@ to_tsquery('simple', 'alm-ace-0450')")
        assert [r[0] for r in await cur.fetchall()] == [data.chunk_a_public]
