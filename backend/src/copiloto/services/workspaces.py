"""Alta de workspaces desde plantillas de roles o desde un manifiesto workspace.yaml."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from copiloto.db.pool import AsyncPool
from copiloto.domain.errors import DuplicateWorkspaceError, SeedError
from copiloto.domain.models import WorkspaceRecord
from copiloto.ingestion.pipeline import slugify
from copiloto.repositories.workspaces import WorkspaceRepository

WorkspaceTemplate = Literal["comercial", "salud", "generica"]

_MAX_SLUG_LEN = 48
_MAX_SLUG_ATTEMPTS = 50


class RoleSpec(BaseModel):
    """Definición de un rol dentro de una plantilla o manifiesto."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(pattern=r"^[a-z_]{2,32}$")
    label: str = Field(min_length=1)
    rank: int
    can_manage_kb: bool = False
    color: str = Field(default="#64748b", pattern=r"^#[0-9a-fA-F]{6}$")


class SuggestedQuestion(BaseModel):
    """Pregunta sugerida en la UI para un rol determinado."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: str
    tag: str
    text: str = Field(min_length=1)


class WorkspaceManifest(BaseModel):
    """Contenido validado de un archivo workspace.yaml."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    slug: str = Field(pattern=r"^[a-z0-9-]{3,48}$")
    name: str = Field(min_length=1)
    description: str = ""
    industry: str = "general"
    accent_color: str = Field(default="#6366f1", pattern=r"^#[0-9a-fA-F]{6}$")
    roles: list[RoleSpec] = Field(min_length=1)
    suggested_questions: list[SuggestedQuestion] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_roles(self) -> Self:
        keys = [r.key for r in self.roles]
        if len(set(keys)) != len(keys):
            raise ValueError("hay claves de rol repetidas")
        if not any(r.can_manage_kb for r in self.roles):
            raise ValueError("al menos un rol debe tener can_manage_kb=true")
        unknown = sorted({q.role for q in self.suggested_questions} - set(keys))
        if unknown:
            raise ValueError(f"suggested_questions usa roles inexistentes: {', '.join(unknown)}")
        return self

    @property
    def admin_role(self) -> str:
        """Primer rol con permiso para administrar la base de conocimiento."""
        return next(r.key for r in self.roles if r.can_manage_kb)


def _role(key: str, label: str, rank: int, color: str, *, admin: bool = False) -> RoleSpec:
    return RoleSpec(key=key, label=label, rank=rank, can_manage_kb=admin, color=color)


ROLE_TEMPLATES: Mapping[WorkspaceTemplate, tuple[RoleSpec, ...]] = MappingProxyType(
    {
        "comercial": (
            _role("vendedor", "Vendedor / Operador", 1, "#0ea5e9"),
            _role("supervisor", "Supervisor comercial", 2, "#f59e0b"),
            _role("direccion", "Dirección y RRHH", 3, "#8b5cf6", admin=True),
        ),
        "salud": (
            _role("recepcion", "Recepción / Administración", 1, "#0ea5e9"),
            _role("profesional", "Médicos y Enfermería", 2, "#10b981"),
            _role("direccion_rrhh", "Dirección médica y RRHH", 3, "#8b5cf6", admin=True),
        ),
        "generica": (
            _role("operador", "Operador", 1, "#0ea5e9"),
            _role("supervisor", "Supervisor", 2, "#f59e0b"),
            _role("direccion", "Dirección", 3, "#8b5cf6", admin=True),
        ),
    }
)


def load_manifest(path: Path) -> WorkspaceManifest:
    """Lee y valida un workspace.yaml."""
    try:
        return WorkspaceManifest.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise SeedError(f"Manifiesto inválido en {path}: {exc}") from exc


class WorkspaceService:
    """Crea workspaces con el rol app_api (que solo tiene SELECT e INSERT sobre el catálogo)."""

    def __init__(self, api_pool: AsyncPool) -> None:
        self._repo = WorkspaceRepository(api_pool)

    async def create_workspace(
        self,
        name: str,
        description: str = "",
        template: WorkspaceTemplate = "generica",
    ) -> WorkspaceRecord:
        """Crea un workspace vacío con los roles de la plantilla y un slug único."""
        # TODO(fase-7): completar junto con el endpoint POST /workspaces
        base = slugify(name)[: _MAX_SLUG_LEN - 3].strip("-")
        if len(base) < 3:
            base = f"ws-{base}".rstrip("-")
            base = base if len(base) >= 3 else "workspace"

        for attempt in range(1, _MAX_SLUG_ATTEMPTS + 1):
            manifest = WorkspaceManifest(
                slug=base if attempt == 1 else f"{base}-{attempt}",
                name=name.strip(),
                description=description.strip(),
                industry=template,
                roles=list(ROLE_TEMPLATES[template]),
            )
            try:
                return await self.create_from_manifest(manifest, is_demo=False)
            except DuplicateWorkspaceError:
                continue
        raise DuplicateWorkspaceError(f"No se encontró un slug libre para '{name}'.")

    async def create_from_manifest(
        self,
        manifest: WorkspaceManifest,
        *,
        is_demo: bool,
    ) -> WorkspaceRecord:
        """Crea el workspace, sus roles y sus preguntas sugeridas en una transacción."""
        return await self._repo.create(
            slug=manifest.slug,
            name=manifest.name,
            description=manifest.description,
            industry=manifest.industry,
            accent_color=manifest.accent_color,
            suggested_questions=[q.model_dump() for q in manifest.suggested_questions],
            roles=[(r.key, r.label, r.rank, r.can_manage_kb, r.color) for r in manifest.roles],
            is_demo=is_demo,
        )
