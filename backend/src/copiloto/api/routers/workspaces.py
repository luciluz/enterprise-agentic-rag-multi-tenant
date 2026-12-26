"""Catálogo de workspaces: público en la demo, sin rol."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from copiloto.api.deps import get_workspace_repo, get_workspace_service
from copiloto.api.schemas import WorkspaceCreate, WorkspaceOut
from copiloto.repositories.workspaces import WorkspaceRepository
from copiloto.services.workspaces import WorkspaceService

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.get("")
async def list_workspaces(
    workspaces: Annotated[WorkspaceRepository, Depends(get_workspace_repo)],
) -> list[WorkspaceOut]:
    """Lista los workspaces con sus roles y preguntas sugeridas."""
    return [WorkspaceOut.build(ws, roles) for ws, roles in await workspaces.list_all()]


@router.post("", status_code=201)
async def create_workspace(
    body: WorkspaceCreate,
    service: Annotated[WorkspaceService, Depends(get_workspace_service)],
    workspaces: Annotated[WorkspaceRepository, Depends(get_workspace_repo)],
) -> WorkspaceOut:
    """Crea un workspace vacío con los roles de la plantilla."""
    workspace = await service.create_workspace(body.name, body.description, body.template)
    return WorkspaceOut.build(workspace, await workspaces.list_roles(workspace.id))
