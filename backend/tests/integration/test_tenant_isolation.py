"""Tests de integración de aislamiento multi-tenant y RBAC sobre búsqueda híbrida."""

from __future__ import annotations

import pytest
from tenant_seed import seed_two_tenants_with_restricted_docs

from copiloto.db.pool import AsyncPool
from copiloto.domain.context import TenantScope
from copiloto.domain.models import SearchFilters
from copiloto.repositories.chunks import ChunkRepository
from copiloto.retrieval.embeddings import FakeEmbedder
from copiloto.retrieval.hybrid import HybridSearcher
from copiloto.settings import Settings

pytestmark = pytest.mark.integration


async def test_same_query_across_tenants_shares_zero_ids_and_rbac_blocks_restricted_slug(
    test_settings: Settings,
    api_pool: AsyncPool,
) -> None:
    """La misma query en A y B no comparte ids; vendedor jamás recupera chunks restringidos."""
    embedder = FakeEmbedder()
    (
        ws_a,
        ws_b,
        chunk_a_pub,
        chunk_a_sec,
        chunk_b_pub,
    ) = await seed_two_tenants_with_restricted_docs(
        test_settings,
        embedder,
    )
    searcher = HybridSearcher(api_pool, embedder)
    chunk_repo = ChunkRepository(api_pool)

    scope_a_vendedor = TenantScope(ws_a, "vendedor")
    scope_a_direccion = TenantScope(ws_a, "direccion")
    scope_b_vendedor = TenantScope(ws_b, "vendedor")

    hits_a = await searcher.search(scope_a_vendedor, "descuento comercial ALM-ACE-0450")
    hits_b = await searcher.search(scope_b_vendedor, "descuento comercial ALM-ACE-0450")

    ids_a = {h.chunk_id for h in hits_a}
    ids_b = {h.chunk_id for h in hits_b}
    assert ids_a == {chunk_a_pub}
    assert ids_b == {chunk_b_pub}
    assert ids_a.isdisjoint(ids_b)

    # Vendedor tampoco recibe nada filtrando explícitamente por el slug del documento restringido
    filtered_restricted = await searcher.search(
        scope_a_vendedor,
        "CANARIO-DST-7F3A ALM-ACE-0450 descuento",
        filters=SearchFilters(document_slug="plan-secreto"),
    )
    assert filtered_restricted == []

    # get_visible tampoco devuelve ni el chunk restringido ni el de otro tenant para vendedor
    visible_vendedor = await chunk_repo.get_visible(
        scope_a_vendedor,
        [chunk_a_pub, chunk_a_sec, chunk_b_pub],
    )
    assert set(visible_vendedor.keys()) == {chunk_a_pub}

    # Dirección en A sí ve el documento confidencial de A, pero nunca el chunk de B
    hits_dir = await searcher.search(
        scope_a_direccion,
        "ALM-ACE-0450",
        filters=SearchFilters(document_slug="plan-secreto"),
    )
    assert [h.chunk_id for h in hits_dir] == [chunk_a_sec]
