"""Tests de integración para HybridSearcher sobre PostgreSQL + pgvector + FTS es_unaccent."""

from __future__ import annotations

from uuid import UUID

import numpy as np
import psycopg
import pytest

from copiloto.db.pool import AsyncPool
from copiloto.domain.context import TenantScope
from copiloto.domain.models import SearchFilters
from copiloto.ingestion.codes import extract_codes
from copiloto.retrieval.embeddings import FakeEmbedder
from copiloto.retrieval.hybrid import HybridSearcher
from copiloto.settings import Settings

pytestmark = pytest.mark.integration


async def _seed_hybrid_data(
    settings: Settings,
    embedder: FakeEmbedder,
) -> tuple[UUID, dict[str, int]]:
    """Crea un workspace con 3 documentos y chunks reales para probar los 3 canales."""
    async with await psycopg.AsyncConnection.connect(settings.dsn("owner", test=True)) as conn:
        from pgvector.psycopg import register_vector_async

        await register_vector_async(conn)
        async with conn.transaction(), conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO workspaces (slug, name) "
                "VALUES ('dist-hybrid', 'Dist Hybrid') RETURNING id"
            )
            row = await cur.fetchone()
            assert row is not None
            ws_id: UUID = row[0]

            await cur.execute(
                """
                INSERT INTO workspace_roles (workspace_id, key, label, rank, can_manage_kb)
                VALUES
                  (%s, 'vendedor', 'Vendedor', 1, false),
                  (%s, 'direccion', 'Dirección', 2, true)
                """,
                (ws_id, ws_id),
            )

            docs_spec = [
                ("catalogo-skus", "Catálogo de SKUs", "comercial"),
                ("pol-credito", "Política de Crédito", "finanzas"),
                ("manual-zonas", "Manual de Zonas", "logistica"),
            ]
            doc_ids: dict[str, UUID] = {}
            for slug, title, cat in docs_spec:
                await cur.execute(
                    """
                    INSERT INTO documents (
                      workspace_id, slug, title, category, allowed_roles,
                      source_filename, mime_type, file_sha256, storage_path, status
                    ) VALUES (
                      %s, %s, %s, %s, ARRAY['vendedor', 'direccion'],
                      %s, 'text/markdown', %s, '/tmp/doc.md', 'ready'
                    ) RETURNING id
                    """,
                    (ws_id, slug, title, cat, f"{slug}.md", f"sha-{slug}"),
                )
                drow = await cur.fetchone()
                assert drow is not None
                doc_ids[slug] = drow[0]

            chunks_spec = [
                (
                    "aceite",
                    "catalogo-skus",
                    "comercial",
                    0,
                    "Almacén",
                    "| ALM-ACE-0450 | Aceite girasol 900 ml | 3 cajas | $24.500 |",
                ),
                (
                    "lavandina",
                    "catalogo-skus",
                    "comercial",
                    1,
                    "Limpieza",
                    "| LIM-LAV-2210 | Lavandina concentrada 2 L | 5 cajas | $18.200 |",
                ),
                (
                    "credito",
                    "pol-credito",
                    "finanzas",
                    0,
                    "Límites de crédito",
                    "El límite de crédito para clientes con calificación B es de $2.500.000.",
                ),
                (
                    "zonas",
                    "manual-zonas",
                    "logistica",
                    0,
                    "Horarios de corte",
                    "La zona Z5 tiene horario de corte a las 11:00 horas y reparto los martes.",
                ),
            ]

            texts = [c[5] for c in chunks_spec]
            vectors = await embedder.embed_documents(texts)
            chunk_ids: dict[str, int] = {}

            for (key, doc_slug, cat, idx, sec, content), vec in zip(
                chunks_spec, vectors, strict=True
            ):
                await cur.execute(
                    """
                    INSERT INTO chunks (
                      workspace_id, document_id, chunk_index, section_title, content,
                      char_start, char_end, token_estimate, codes,
                      allowed_roles, category, embedding
                    ) VALUES (
                      %s, %s, %s, %s, %s,
                      0, %s, 20, %s, ARRAY['vendedor', 'direccion'], %s, %s
                    ) RETURNING id
                    """,
                    (
                        ws_id,
                        doc_ids[doc_slug],
                        idx,
                        sec,
                        content,
                        len(content),
                        extract_codes(content),
                        cat,
                        np.asarray(vec, dtype=np.float32),
                    ),
                )
                crow = await cur.fetchone()
                assert crow is not None
                chunk_ids[key] = int(crow[0])

    return ws_id, chunk_ids


async def test_hybrid_search_exact_code_unaccent_filters_and_channels(
    test_settings: Settings,
    api_pool: AsyncPool,
) -> None:
    """LIM-LAV-2210 sale 1°, 'credito' encuentra 'crédito', filtros y ranks funcionan."""
    embedder = FakeEmbedder()
    ws_id, ids = await _seed_hybrid_data(test_settings, embedder)
    searcher = HybridSearcher(api_pool, embedder)
    scope = TenantScope(ws_id, "vendedor")

    # 1) Búsqueda por SKU exacto: el chunk de la tabla LIM-LAV-2210 sale primero con rank code=#1
    code_hits = await searcher.search(scope, "¿Cuál es el precio de LIM-LAV-2210?")
    assert code_hits
    assert code_hits[0].chunk_id == ids["lavandina"]
    assert code_hits[0].ranks.get("code") == 1
    assert "lexical" in code_hits[0].ranks
    assert "semantic" in code_hits[0].ranks

    # 2) Búsqueda sin tilde ("credito") encuentra "crédito" con tilde
    lex_hits = await searcher.search(scope, "limite de credito calificacion")
    assert lex_hits
    assert lex_hits[0].chunk_id == ids["credito"]
    assert lex_hits[0].ranks.get("lexical") == 1

    # 3) Filtro por categoría exacta
    cat_hits = await searcher.search(
        scope,
        "horario reparto",
        filters=SearchFilters(category="logistica"),
    )
    assert [h.chunk_id for h in cat_hits] == [ids["zonas"]]
    assert all(h.category == "logistica" for h in cat_hits)

    # 4) Filtro por document_slug
    doc_hits = await searcher.search(
        scope,
        "cajas precio",
        filters=SearchFilters(document_slug="catalogo-skus"),
    )
    assert {h.chunk_id for h in doc_hits} == {ids["aceite"], ids["lavandina"]}
    assert all(h.document_slug == "catalogo-skus" for h in doc_hits)

    # 5) search_channel individual para ablación
    only_code = await searcher.search_channel(scope, "LIM-LAV-2210", "code", top_k=5)
    assert only_code == [ids["lavandina"]]
