"""Componentes de representación vectorial y recuperación híbrida."""

from copiloto.retrieval.embeddings import (
    CachedEmbedder,
    Embedder,
    FakeEmbedder,
    GeminiEmbedder,
    l2_normalize,
)
from copiloto.retrieval.hybrid import (
    HybridExplanation,
    HybridSearcher,
    RetrievedChunk,
    SearchFilters,
)
from copiloto.retrieval.lexical import SPANISH_STOPWORDS, build_tsquery
from copiloto.retrieval.rrf import FusedHit, fuse

__all__ = [
    "SPANISH_STOPWORDS",
    "CachedEmbedder",
    "Embedder",
    "FakeEmbedder",
    "FusedHit",
    "GeminiEmbedder",
    "HybridExplanation",
    "HybridSearcher",
    "RetrievedChunk",
    "SearchFilters",
    "build_tsquery",
    "fuse",
    "l2_normalize",
]
