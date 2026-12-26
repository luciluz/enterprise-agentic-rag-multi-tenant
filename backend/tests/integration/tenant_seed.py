"""Datos mínimos compartidos por los tests de aislamiento: dos tenants y un doc confidencial."""

from __future__ import annotations

from uuid import UUID

import numpy as np
import psycopg
from pgvector.psycopg import register_vector_async

from copiloto.ingestion.codes import extract_codes
from copiloto.retrieval.embeddings import FakeEmbedder
from copiloto.settings import Settings


async def seed_two_tenants_with_restricted_docs(
    settings: Settings,
    embedder: FakeEmbedder,
) -> tuple[UUID, UUID, int, int, int]:
    """Crea dos tenants con contenido similar y un documento confidencial solo para dirección."""
    shared_query_text = "Condiciones de descuento comercial y SKU ALM-ACE-0450."
    secret_text = (
        "Plan confidencial CANARIO-DST-7F3A: descuento especial y SKU ALM-ACE-0450 en dirección."
    )
    vecs = await embedder.embed_documents([shared_query_text, secret_text, shared_query_text])

    async with await psycopg.AsyncConnection.connect(settings.dsn("owner", test=True)) as conn:
        await register_vector_async(conn)
        async with conn.transaction(), conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO workspaces (slug, name) VALUES ('tenant-a', 'Tenant A') RETURNING id"
            )
            row = await cur.fetchone()
            assert row is not None
            ws_a: UUID = row[0]

            await cur.execute(
                "INSERT INTO workspaces (slug, name) VALUES ('tenant-b', 'Tenant B') RETURNING id"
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

            # Doc público en A
            await cur.execute(
                """
                INSERT INTO documents (
                  workspace_id, slug, title, category, allowed_roles,
                  source_filename, mime_type, file_sha256, storage_path, status
                ) VALUES (
                  %s, 'pol-comercial', 'Política Comercial A', 'comercial',
                  ARRAY['vendedor', 'direccion'], 'a1.md', 'text/markdown',
                  'sha1', '/tmp/a1', 'ready'
                ) RETURNING id
                """,
                (ws_a,),
            )
            row = await cur.fetchone()
            assert row is not None
            doc_a_pub: UUID = row[0]

            # Doc restringido en A (solo direccion)
            await cur.execute(
                """
                INSERT INTO documents (
                  workspace_id, slug, title, category, allowed_roles, confidentiality,
                  source_filename, mime_type, file_sha256, storage_path, status
                ) VALUES (
                  %s, 'plan-secreto', 'Plan Secreto Dirección', 'direccion',
                  ARRAY['direccion'], 'confidential',
                  'a2.md', 'text/markdown', 'sha2', '/tmp/a2', 'ready'
                ) RETURNING id
                """,
                (ws_a,),
            )
            row = await cur.fetchone()
            assert row is not None
            doc_a_sec: UUID = row[0]

            # Doc público en B con el mismo texto y el mismo código ALM-ACE-0450
            await cur.execute(
                """
                INSERT INTO documents (
                  workspace_id, slug, title, category, allowed_roles,
                  source_filename, mime_type, file_sha256, storage_path, status
                ) VALUES (
                  %s, 'pol-comercial', 'Política Comercial B', 'comercial',
                  ARRAY['vendedor'], 'b1.md', 'text/markdown', 'sha3', '/tmp/b1', 'ready'
                ) RETURNING id
                """,
                (ws_b,),
            )
            row = await cur.fetchone()
            assert row is not None
            doc_b_pub: UUID = row[0]

            inserted_chunks: list[int] = []
            specs = [
                (
                    ws_a,
                    doc_a_pub,
                    ["vendedor", "direccion"],
                    "comercial",
                    shared_query_text,
                    vecs[0],
                ),
                (ws_a, doc_a_sec, ["direccion"], "direccion", secret_text, vecs[1]),
                (ws_b, doc_b_pub, ["vendedor"], "comercial", shared_query_text, vecs[2]),
            ]
            for ws_id, doc_id, roles, cat, text, vec in specs:
                await cur.execute(
                    """
                    INSERT INTO chunks (
                      workspace_id, document_id, chunk_index, section_title, content,
                      char_start, char_end, token_estimate, codes,
                      allowed_roles, category, embedding
                    ) VALUES (
                      %s, %s, 0, 'Sección', %s,
                      0, %s, 15, %s, %s, %s, %s
                    ) RETURNING id
                    """,
                    (
                        ws_id,
                        doc_id,
                        text,
                        len(text),
                        extract_codes(text),
                        roles,
                        cat,
                        np.asarray(vec, dtype=np.float32),
                    ),
                )
                crow = await cur.fetchone()
                assert crow is not None
                inserted_chunks.append(int(crow[0]))

    return ws_a, ws_b, inserted_chunks[0], inserted_chunks[1], inserted_chunks[2]
