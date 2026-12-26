"""Tool `search_knowledge_base`: búsqueda híbrida dentro del scope del turno."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from copiloto.agent.tools.base import (
    ToolContext,
    ToolResult,
    chunk_payload,
    describe_chunks,
    untrusted,
)
from copiloto.domain.models import SearchFilters

MAX_TEXT_CHARS = 1200


class SearchKnowledgeBaseArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(
        ...,
        min_length=3,
        max_length=300,
        description="Consulta en lenguaje natural; incluí códigos exactos si los hay",
    )
    category: str | None = Field(None, description="Categoría exacta (ver list_documents)")
    document: str | None = Field(None, description="slug del documento para acotar la búsqueda")
    top_k: int = Field(6, ge=1, le=10)


class SearchKnowledgeBaseTool:
    """Recupera fragmentos relevantes y los habilita como evidencia citable."""

    name = "search_knowledge_base"
    description = (
        "Busca fragmentos relevantes en la documentación interna, por significado, palabras y "
        "códigos exactos. Cada resultado trae el chunk_id que después se cita."
    )
    args_model = SearchKnowledgeBaseArgs

    def status_label(self, args: SearchKnowledgeBaseArgs) -> str:
        return f"Buscando en {args.category or 'toda la base'}: «{args.query}»"

    async def run(self, args: SearchKnowledgeBaseArgs, ctx: ToolContext) -> ToolResult:
        chunks = await ctx.searcher.search(
            ctx.scope,
            args.query,
            filters=SearchFilters(category=args.category, document_slug=args.document),
            top_k=args.top_k,
        )
        ctx.turn.register(chunks)

        hint: str | None = None
        if not chunks:
            hint = "Sin resultados: probá otra formulación o quitá los filtros."
        elif any(len(c.content) > MAX_TEXT_CHARS for c in chunks):
            hint = "Hay textos recortados (truncated): leelos con get_document_context."
        return ToolResult(
            ok=True,
            data=untrusted(
                {"results": [chunk_payload(c, max_chars=MAX_TEXT_CHARS) for c in chunks]}
            ),
            hint=hint,
            summary=describe_chunks(chunks) if chunks else "Sin resultados",
            result_count=len(chunks),
            chunk_ids=[c.chunk_id for c in chunks],
        )
