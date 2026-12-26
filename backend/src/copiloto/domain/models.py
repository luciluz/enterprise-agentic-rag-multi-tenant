"""Modelos de dominio compartidos entre repositorios, ingesta y servicios."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class OutlineItem:
    """Entrada del índice jerárquico de un documento."""

    level: int
    title: str
    page: int | None = None

    def to_dict(self) -> dict[str, int | str | None]:
        """Serializa el ítem para persistirlo en documents.outline (JSONB)."""
        return {"level": self.level, "title": self.title, "page": self.page}


@dataclass(frozen=True, slots=True)
class WorkspaceRecord:
    """Representación de una fila de workspaces."""

    id: UUID
    slug: str
    name: str
    description: str
    industry: str
    accent_color: str
    is_demo: bool


@dataclass(frozen=True, slots=True)
class RoleRecord:
    """Representación de un rol definido en workspace_roles."""

    workspace_id: UUID
    key: str
    label: str
    rank: int
    can_manage_kb: bool
    color: str


@dataclass(frozen=True, slots=True)
class DocumentRecord:
    """Representación de una fila de documents."""

    id: UUID
    workspace_id: UUID
    slug: str
    title: str
    category: str
    allowed_roles: list[str]
    confidentiality: str
    source_filename: str
    mime_type: str
    file_sha256: str
    storage_path: str
    status: str
    page_count: int | None = None
    summary: str = ""
    outline: list[dict[str, Any]] = field(default_factory=list)
    content_md: str | None = None
    error: str | None = None
    chunk_count: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class IngestionJob:
    """Representación de una tarea en la cola ingestion_jobs."""

    id: int
    workspace_id: UUID
    document_id: UUID
    status: str
    attempts: int
    run_after: datetime
    last_error: str | None = None
