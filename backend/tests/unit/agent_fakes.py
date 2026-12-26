"""Dobles en memoria de las dependencias del agente para tests offline."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, cast
from uuid import UUID, uuid5

from copiloto.agent.state import TurnState
from copiloto.agent.tools.base import ToolContext
from copiloto.domain.context import TenantScope
from copiloto.domain.models import DocumentRecord, RetrievedChunk, SearchFilters
from copiloto.repositories.chunks import ChunkRepository
from copiloto.repositories.documents import DocumentRepository
from copiloto.retrieval.hybrid import HybridSearcher

WORKSPACE_ID = UUID("00000000-0000-0000-0000-00000000000a")


def make_chunk(
    chunk_id: int, content: str = "El plazo es de 10 días corridos.", slug: str = "devoluciones"
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=uuid5(WORKSPACE_ID, slug),
        document_slug=slug,
        document_title=f"Título de {slug}",
        category="logistica",
        section_title="1.1 Plazos",
        page_start=2,
        page_end=2,
        chunk_index=chunk_id,
        content=content,
        score=0.0,
        ranks={},
    )


class FakeSearcher:
    """Devuelve siempre los mismos chunks y registra las consultas."""

    def __init__(self, results: Sequence[RetrievedChunk], error: Exception | None = None) -> None:
        self.results = list(results)
        self.error = error
        self.queries: list[str] = []

    async def search(
        self, scope: TenantScope, query: str, *, filters: SearchFilters, top_k: int
    ) -> list[RetrievedChunk]:
        self.queries.append(query)
        if self.error is not None:
            raise self.error
        return self.results[:top_k]


class FakeChunks:
    """Solo "ve" los chunks recibidos; el resto se comporta como inexistente."""

    def __init__(self, visible: Sequence[RetrievedChunk]) -> None:
        self.visible = {c.chunk_id: c for c in visible}

    async def get_visible(
        self, scope: TenantScope, chunk_ids: Sequence[int]
    ) -> dict[int, RetrievedChunk]:
        return {i: self.visible[i] for i in chunk_ids if i in self.visible}

    async def neighbors(
        self, scope: TenantScope, chunk_id: int, before: int = 1, after: int = 1
    ) -> list[RetrievedChunk]:
        if chunk_id not in self.visible:
            return []
        wanted = range(chunk_id - before, chunk_id + after + 1)
        return [self.visible[i] for i in wanted if i in self.visible]


class FakeDocuments:
    def __init__(self, documents: Sequence[DocumentRecord] = ()) -> None:
        self.documents = list(documents)

    async def list_ready(self, scope: TenantScope) -> list[DocumentRecord]:
        return self.documents


def make_context(
    chunks: Sequence[RetrievedChunk] = (),
    *,
    searcher: FakeSearcher | None = None,
    visible: Sequence[RetrievedChunk] | None = None,
    documents: Sequence[DocumentRecord] = (),
) -> ToolContext:
    fake_searcher: Any = searcher or FakeSearcher(chunks)
    fake_chunks: Any = FakeChunks(chunks if visible is None else visible)
    fake_documents: Any = FakeDocuments(documents)
    return ToolContext(
        scope=TenantScope(WORKSPACE_ID, "vendedor"),
        workspace_name="Empresa Demo",
        searcher=cast(HybridSearcher, fake_searcher),
        chunks=cast(ChunkRepository, fake_chunks),
        documents=cast(DocumentRepository, fake_documents),
        turn=TurnState(),
    )
