"""Contexto de seguridad por tenant y rol."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class TenantScope:
    """Alcance de autorización inyectado en consultas SQL y en PostgreSQL RLS."""

    workspace_id: UUID
    role: str | None = None  # None solo para app_worker
