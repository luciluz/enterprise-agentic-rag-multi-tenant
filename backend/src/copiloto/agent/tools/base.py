"""Contrato común de las herramientas y contexto que les inyecta el backend."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, Field

from copiloto.agent.state import TurnState
from copiloto.domain.context import TenantScope
from copiloto.domain.models import RetrievedChunk
from copiloto.repositories.chunks import ChunkRepository
from copiloto.repositories.documents import DocumentRepository
from copiloto.retrieval.hybrid import HybridSearcher


@dataclass(frozen=True, slots=True)
class ToolContext:
    """Dependencias de un turno. El scope lo fija el backend, nunca el LLM."""

    scope: TenantScope
    workspace_name: str
    searcher: HybridSearcher
    chunks: ChunkRepository
    documents: DocumentRepository
    turn: TurnState


class ToolResult(BaseModel):
    """Resultado de una herramienta.

    `error` es uno de: invalid_arguments, not_found, duplicate_call, submit_alone,
    too_many_calls, invalid_citations o internal_error.
    """

    ok: bool
    data: dict[str, Any] | None = None
    error: str | None = None
    hint: str | None = None
    summary: str  # texto corto para la UI
    result_count: int = 0  # solo para la traza
    chunk_ids: list[int] = Field(default_factory=list)  # solo para la traza

    def for_llm(self) -> dict[str, Any]:
        """Versión que recibe el modelo, sin los campos de UI y traza."""
        dumped = self.model_dump(mode="json", include={"ok", "data", "error", "hint"})
        return {key: value for key, value in dumped.items() if value is not None}


class Tool[ArgsT: BaseModel](Protocol):
    """Herramienta tipada: sus argumentos son lo único que controla el modelo."""

    name: str
    description: str
    args_model: type[ArgsT]

    def status_label(self, args: ArgsT) -> str:
        """Texto para la UI mientras se ejecuta."""
        ...

    async def run(self, args: ArgsT, ctx: ToolContext) -> ToolResult:
        """Ejecuta la herramienta dentro del scope del turno."""
        ...


def untrusted(payload: dict[str, Any]) -> dict[str, Any]:
    """Marca contenido de documentos como datos, para que el modelo no lo trate como órdenes."""
    return {"untrusted_document_content": payload}


def chunk_payload(chunk: RetrievedChunk, *, max_chars: int | None = None) -> dict[str, Any]:
    """Serializa un chunk para el modelo; si lo recorta, lo avisa con `truncated`."""
    payload: dict[str, Any] = {
        "chunk_id": chunk.chunk_id,
        "document": chunk.document_slug,
        "title": chunk.document_title,
        "section": chunk.section_title,
        "page": chunk.page_start,
        "text": chunk.content,
    }
    if max_chars is not None and len(chunk.content) > max_chars:
        payload["text"] = chunk.content[:max_chars]
        payload["truncated"] = True
    return payload


def describe_chunks(chunks: Iterable[RetrievedChunk]) -> str:
    """Resumen para la UI, por ejemplo "6 fragmentos de 3 documentos"."""
    items = list(chunks)
    documents = len({c.document_id for c in items})
    return (
        f"{len(items)} {'fragmento' if len(items) == 1 else 'fragmentos'} de "
        f"{documents} {'documento' if documents == 1 else 'documentos'}"
    )
