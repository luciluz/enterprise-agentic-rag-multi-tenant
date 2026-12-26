"""Hidratación de las fuentes citadas desde la DB bajo RLS (nunca desde el texto del modelo)."""

from __future__ import annotations

from collections.abc import Sequence

from copiloto.agent.grounding import VerifiedCitation
from copiloto.domain.context import TenantScope
from copiloto.domain.models import SourceRef
from copiloto.repositories.chunks import ChunkRepository

_SNIPPET_CHARS = 280


def _snippet(content: str) -> str:
    text = " ".join(content.split())
    return text if len(text) <= _SNIPPET_CHARS else text[: _SNIPPET_CHARS - 1].rstrip() + "…"


class SourceResolver:
    """Convierte citas verificadas en `SourceRef`; omite las que ya no son visibles."""

    def __init__(self, chunks: ChunkRepository) -> None:
        self._chunks = chunks

    async def resolve(
        self, scope: TenantScope, citations: Sequence[VerifiedCitation]
    ) -> list[SourceRef]:
        """Devuelve las fuentes visibles para el scope, en el orden de las citas."""
        visible = await self._chunks.get_visible(scope, [c.chunk_id for c in citations])
        return [
            SourceRef(
                marker=citation.marker,
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                document_slug=chunk.document_slug,
                document_title=chunk.document_title,
                category=chunk.category,
                confidentiality=chunk.confidentiality,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                section_title=chunk.section_title,
                snippet=_snippet(chunk.content),
                quote=citation.quote,
                quote_verified=citation.quote_verified,
            )
            for citation in citations
            if (chunk := visible.get(citation.chunk_id)) is not None
        ]
