"""Esquemas de entrada y salida de la API (§6)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from copiloto.agent.state import StepTrace
from copiloto.domain.context import RequestContext
from copiloto.domain.models import (
    DocumentRecord,
    MessageRecord,
    RoleRecord,
    SourceRef,
    WorkspaceRecord,
)
from copiloto.llm.protocol import TokenUsage
from copiloto.services.documents import DocumentView
from copiloto.services.workspaces import SuggestedQuestion, WorkspaceTemplate

Confidentiality = Literal["public", "internal", "confidential"]
Category = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ── Workspaces ───────────────────────────────


class WorkspaceCreate(_Input):
    """Alta de un workspace con roles de plantilla."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    template: WorkspaceTemplate = "generica"


class RoleOut(_Output):
    """Rol disponible en un workspace."""

    key: str
    label: str
    rank: int
    can_manage_kb: bool
    color: str


class WorkspaceOut(BaseModel):
    """Workspace con lo que necesita el selector de la UI."""

    id: UUID
    slug: str
    name: str
    description: str
    industry: str
    accent_color: str
    is_demo: bool
    roles: list[RoleOut]
    suggested_questions: list[SuggestedQuestion]

    @classmethod
    def build(cls, workspace: WorkspaceRecord, roles: list[RoleRecord]) -> Self:
        """Combina el workspace con sus roles."""
        return cls(
            id=workspace.id,
            slug=workspace.slug,
            name=workspace.name,
            description=workspace.description,
            industry=workspace.industry,
            accent_color=workspace.accent_color,
            is_demo=workspace.is_demo,
            roles=[RoleOut.model_validate(r) for r in roles],
            suggested_questions=[
                SuggestedQuestion.model_validate(q) for q in workspace.suggested_questions
            ],
        )


# ── Documentos ───────────────────────────────


class DocumentOut(_Output):
    """Documento visible. `allowed_roles` y `error` solo se informan a quien administra la KB."""

    id: UUID
    slug: str
    title: str
    category: str
    confidentiality: Confidentiality
    status: Literal["pending", "processing", "ready", "failed"]
    source_filename: str
    mime_type: str
    page_count: int | None
    chunk_count: int
    summary: str
    created_at: datetime
    updated_at: datetime
    allowed_roles: list[str] | None
    error: str | None

    @classmethod
    def build(cls, document: DocumentRecord, ctx: RequestContext) -> Self:
        """Adapta el documento a lo que puede ver el rol."""
        out = cls.model_validate(document)
        if not ctx.role.can_manage_kb:
            out.allowed_roles = None
            out.error = None
        return out


class DocumentPatch(_Input):
    """Edición parcial: los campos ausentes no cambian."""

    category: Category | None = None
    allowed_roles: list[str] | None = None
    confidentiality: Confidentiality | None = None

    @model_validator(mode="after")
    def _require_change(self) -> Self:
        if not self.model_dump(exclude_none=True):
            raise ValueError("indicá al menos un campo a modificar")
        return self


class ChunkOut(BaseModel):
    """Fragmento dentro de la ventana del Source Inspector."""

    id: int
    index: int
    page_start: int | None
    section_title: str
    content: str
    is_focus: bool


class DocumentViewOut(BaseModel):
    """Ventana de texto extraído alrededor del fragmento citado."""

    document: DocumentOut
    chunks: list[ChunkOut]
    has_before: bool
    has_after: bool

    @classmethod
    def build(cls, view: DocumentView, ctx: RequestContext, focus_chunk: int | None) -> Self:
        """Marca el fragmento en foco."""
        return cls(
            document=DocumentOut.build(view.document, ctx),
            chunks=[
                ChunkOut(
                    id=c.chunk_id,
                    index=c.chunk_index,
                    page_start=c.page_start,
                    section_title=c.section_title,
                    content=c.content,
                    is_focus=c.chunk_id == focus_chunk,
                )
                for c in view.chunks
            ],
            has_before=view.has_before,
            has_after=view.has_after,
        )


# ── Conversaciones ───────────────────────────


class ConversationOut(_Output):
    """Conversación del rol actual."""

    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class MessageCreate(_Input):
    """Pregunta del usuario."""

    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class MessageOut(BaseModel):
    """Mensaje del historial. En las respuestas repite los campos de `answer.final`."""

    id: UUID
    author: Literal["user", "assistant"]
    content: str
    status: Literal["ok", "abstained", "budget_exhausted", "error"]
    created_at: datetime
    citations: list[SourceRef] = Field(default_factory=list)
    abstained: bool | None = None
    follow_up_questions: list[str] = Field(default_factory=list)
    trace: list[StepTrace] = Field(default_factory=list)
    usage: TokenUsage | None = None
    latency_ms: int | None = None
    model: str | None = None

    @classmethod
    def build(cls, message: MessageRecord) -> Self:
        """Despliega la columna `trace`, que además guarda el modelo y las repreguntas."""
        trace = message.trace or {}
        return cls.model_validate(
            {
                "id": message.id,
                "author": message.author,
                "content": message.content,
                "status": message.status,
                "created_at": message.created_at,
                "citations": message.citations,
                "abstained": message.abstained,
                "follow_up_questions": trace.get("follow_up_questions", []),
                "trace": trace.get("steps", []),
                "usage": message.usage,
                "latency_ms": message.latency_ms,
                "model": trace.get("model"),
            }
        )
