"""Contexto de seguridad por tenant y rol."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from copiloto.domain.models import RoleRecord, WorkspaceRecord


@dataclass(frozen=True, slots=True)
class TenantScope:
    """Alcance de autorización inyectado en consultas SQL y en PostgreSQL RLS."""

    workspace_id: UUID
    role: str | None = None  # None solo para app_worker


@dataclass(frozen=True, slots=True)
class RequestContext:
    """Workspace y rol ya validados de quien hace la solicitud."""

    workspace: WorkspaceRecord
    role: RoleRecord

    @property
    def scope(self) -> TenantScope:
        """Alcance que aplican los repositorios y RLS."""
        return TenantScope(workspace_id=self.workspace.id, role=self.role.key)
