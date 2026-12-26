"""Buscador híbrido multi-tenant: vector (HNSW) + FTS es_unaccent + códigos exactos con RRF."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from copiloto.db.pool import AsyncPool
from copiloto.domain.context import TenantScope
from copiloto.domain.models import RetrievedChunk, SearchFilters
from copiloto.ingestion.codes import extract_codes
from copiloto.llm.protocol import Embedder
from copiloto.repositories.chunks import ChunkRepository
from copiloto.retrieval.lexical import build_tsquery
from copiloto.retrieval.rrf import FusedHit, fuse

__all__ = [
    "DEFAULT_RRF_WEIGHTS",
    "HybridExplanation",
    "HybridSearcher",
    "RetrievedChunk",
    "SearchFilters",
]

DEFAULT_RRF_WEIGHTS: Mapping[str, float] = MappingProxyType(
    {"semantic": 1.0, "lexical": 1.0, "code": 1.5}
)
_DEFAULT_FILTERS = SearchFilters()


@dataclass(frozen=True, slots=True)
class HybridExplanation:
    """Desglose completo de una búsqueda híbrida para diagnóstico (copiloto search --explain)."""

    query: str
    tsquery: str | None
    extracted_codes: list[str]
    channel_rankings: dict[str, list[int]]
    fused_hits: list[FusedHit]
    results: list[RetrievedChunk]


class HybridSearcher:
    """Combina señal vectorial, léxica y de códigos fusionadas con Reciprocal Rank Fusion."""

    def __init__(
        self,
        pool: AsyncPool,
        embedder: Embedder,
        *,
        k_sem: int = 40,
        k_lex: int = 40,
        k_code: int = 10,
        rrf_k: int = 60,
        weights: Mapping[str, float] = DEFAULT_RRF_WEIGHTS,
    ) -> None:
        self._pool = pool
        self._embedder = embedder
        self._chunks = ChunkRepository(pool)
        self._k_sem = k_sem
        self._k_lex = k_lex
        self._k_code = k_code
        self._rrf_k = rrf_k
        self._weights = dict(weights)

    async def explain(
        self,
        scope: TenantScope,
        query: str,
        *,
        filters: SearchFilters = _DEFAULT_FILTERS,
        top_k: int = 6,
    ) -> HybridExplanation:
        """Ejecuta la búsqueda híbrida devolviendo también los rankings intermedios por canal."""
        clean_query = query.strip()
        if not clean_query or top_k <= 0 or not scope.role:
            return HybridExplanation(
                query=query,
                tsquery=None,
                extracted_codes=[],
                channel_rankings={"semantic": [], "lexical": [], "code": []},
                fused_hits=[],
                results=[],
            )

        qvec = await self._embedder.embed_query(clean_query) if self._k_sem > 0 else None
        tsq = build_tsquery(clean_query) if self._k_lex > 0 else None
        codes = extract_codes(clean_query) if self._k_code > 0 else []

        rankings = await self._chunks.hybrid_candidates(
            scope,
            query_embedding=qvec,
            tsquery=tsq,
            codes=codes,
            filters=filters,
            k_sem=self._k_sem,
            k_lex=self._k_lex,
            k_code=self._k_code,
        )

        fused = fuse(rankings, k=self._rrf_k, weights=self._weights)
        top_hits = fused[:top_k]
        hydrated = await self._chunks.hydrate(scope, top_hits)

        return HybridExplanation(
            query=query,
            tsquery=tsq,
            extracted_codes=codes,
            channel_rankings=rankings,
            fused_hits=top_hits,
            results=hydrated,
        )

    async def search(
        self,
        scope: TenantScope,
        query: str,
        *,
        filters: SearchFilters = _DEFAULT_FILTERS,
        top_k: int = 6,
    ) -> list[RetrievedChunk]:
        """Recupera los top_k chunks más relevantes dentro del scope de tenant y rol."""
        explained = await self.explain(scope, query, filters=filters, top_k=top_k)
        return explained.results

    async def search_channel(
        self,
        scope: TenantScope,
        query: str,
        channel: str,
        top_k: int,
        *,
        filters: SearchFilters = _DEFAULT_FILTERS,
    ) -> list[int]:
        """Ejecuta un único canal ('semantic', 'lexical', 'code' o 'hybrid') para ablaciones."""
        clean_query = query.strip()
        if not clean_query or top_k <= 0 or not scope.role:
            return []

        if channel == "hybrid":
            hits = await self.search(scope, clean_query, filters=filters, top_k=top_k)
            return [h.chunk_id for h in hits]

        if channel == "semantic":
            qvec = await self._embedder.embed_query(clean_query)
            rankings = await self._chunks.hybrid_candidates(
                scope,
                query_embedding=qvec,
                tsquery=None,
                codes=[],
                filters=filters,
                k_sem=top_k,
                k_lex=0,
                k_code=0,
            )
            return rankings["semantic"][:top_k]

        if channel == "lexical":
            tsq = build_tsquery(clean_query)
            if tsq is None:
                return []
            rankings = await self._chunks.hybrid_candidates(
                scope,
                query_embedding=None,
                tsquery=tsq,
                codes=[],
                filters=filters,
                k_sem=0,
                k_lex=top_k,
                k_code=0,
            )
            return rankings["lexical"][:top_k]

        if channel == "code":
            codes = extract_codes(clean_query)
            if not codes:
                return []
            rankings = await self._chunks.hybrid_candidates(
                scope,
                query_embedding=None,
                tsquery=None,
                codes=codes,
                filters=filters,
                k_sem=0,
                k_lex=0,
                k_code=top_k,
            )
            return rankings["code"][:top_k]

        raise ValueError(
            f"Canal desconocido '{channel}'. Valores válidos: semantic, lexical, code, hybrid."
        )
