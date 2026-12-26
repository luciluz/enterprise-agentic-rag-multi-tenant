"""Tool `get_document_context`: fragmentos contiguos o sección completa de un chunk."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from copiloto.agent.tools.base import (
    ToolContext,
    ToolResult,
    chunk_payload,
    describe_chunks,
    untrusted,
)

MAX_SECTION_CHUNKS = 8


class GetDocumentContextArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: int = Field(..., description="chunk_id devuelto por search_knowledge_base")
    mode: Literal["adjacent", "section"] = Field(
        "adjacent", description="adjacent: fragmentos vecinos; section: la sección completa"
    )
    before: int = Field(1, ge=0, le=3)
    after: int = Field(1, ge=0, le=3)


class GetDocumentContextTool:
    """Amplía el contexto de un chunk con los mismos filtros de tenant y rol."""

    name = "get_document_context"
    description = (
        "Lee el texto completo alrededor de un fragmento ya encontrado. Usala si una tabla, lista "
        "o condición parece cortada."
    )
    args_model = GetDocumentContextArgs

    def status_label(self, args: GetDocumentContextArgs) -> str:
        if args.mode == "section":
            return "Leyendo sección completa…"
        return "Leyendo sección contigua…"

    async def run(self, args: GetDocumentContextArgs, ctx: ToolContext) -> ToolResult:
        if args.mode == "section":
            chunks = await ctx.chunks.section(ctx.scope, args.chunk_id, MAX_SECTION_CHUNKS)
        else:
            chunks = await ctx.chunks.neighbors(ctx.scope, args.chunk_id, args.before, args.after)

        if not chunks:  # inexistente, de otro tenant o restringido: misma respuesta
            return ToolResult(
                ok=False,
                error="not_found",
                hint="Ese chunk_id no está disponible; usá ids devueltos por "
                "search_knowledge_base.",
                summary="Fragmento no disponible",
            )

        ctx.turn.register(chunks)
        return ToolResult(
            ok=True,
            data=untrusted({"chunks": [chunk_payload(c) for c in chunks]}),
            summary=describe_chunks(chunks),
            result_count=len(chunks),
            chunk_ids=[c.chunk_id for c in chunks],
        )
