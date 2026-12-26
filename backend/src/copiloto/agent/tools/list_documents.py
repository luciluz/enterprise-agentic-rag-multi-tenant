"""Tool `list_documents`: índice de la documentación visible para el usuario."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from copiloto.agent.tools.base import ToolContext, ToolResult, untrusted

_OUTLINE_TOP = 10


class ListDocumentsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str | None = Field(None, description="Filtrar por categoría exacta")


def _outline_top(outline: list[dict[str, Any]]) -> list[str]:
    if not outline:
        return []
    top_level = min(int(item["level"]) for item in outline)
    return [str(i["title"]) for i in outline if int(i["level"]) == top_level][:_OUTLINE_TOP]


class ListDocumentsTool:
    """Lista categorías y documentos visibles por RLS."""

    name = "list_documents"
    description = (
        "Lista las categorías y los documentos disponibles, con resumen e índice de secciones. "
        "Usala cuando no sepas qué documentación existe."
    )
    args_model = ListDocumentsArgs

    def status_label(self, args: ListDocumentsArgs) -> str:
        return "Revisando documentos disponibles…"

    async def run(self, args: ListDocumentsArgs, ctx: ToolContext) -> ToolResult:
        visible = await ctx.documents.list_ready(ctx.scope)
        selected = [d for d in visible if args.category is None or d.category == args.category]
        data = untrusted(
            {
                "categories": sorted({d.category for d in visible}),
                "documents": [
                    {
                        "slug": d.slug,
                        "title": d.title,
                        "category": d.category,
                        "summary": d.summary,
                        "outline_top": _outline_top(d.outline),
                    }
                    for d in selected
                ],
            }
        )
        count = len(selected)
        return ToolResult(
            ok=True,
            data=data,
            hint=None if selected else "Sin documentos: probá sin filtro de categoría.",
            summary=f"{count} {'documento disponible' if count == 1 else 'documentos disponibles'}",
            result_count=count,
        )
