"""Dependencias compartidas de FastAPI: configuración, pools, servicios e identidad."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Request

from copiloto.db.pool import AsyncPool, DatabasePools
from copiloto.domain.context import RequestContext
from copiloto.domain.errors import ChatUnavailableError, InvalidRoleError, WorkspaceNotFoundError
from copiloto.repositories.conversations import ConversationRepository
from copiloto.repositories.workspaces import WorkspaceRepository
from copiloto.services.chat import ChatService
from copiloto.services.documents import DocumentService
from copiloto.services.workspaces import WorkspaceService
from copiloto.settings import Settings


def get_settings(request: Request) -> Settings:
    """Obtiene la instancia de Settings almacenada en el estado de la aplicación."""
    settings: Settings = request.app.state.settings
    return settings


def get_pools(request: Request) -> DatabasePools:
    """Obtiene los pools de conexiones del estado de la aplicación."""
    pools: DatabasePools = request.app.state.pools
    return pools


def get_api_pool(request: Request) -> AsyncPool:
    """Obtiene el pool con privilegios app_api."""
    return get_pools(request).api


ApiPool = Annotated[AsyncPool, Depends(get_api_pool)]


def get_workspace_repo(pool: ApiPool) -> WorkspaceRepository:
    """Repositorio del catálogo de workspaces."""
    return WorkspaceRepository(pool)


def get_workspace_service(pool: ApiPool) -> WorkspaceService:
    """Servicio de alta de workspaces."""
    return WorkspaceService(pool)


def get_conversation_repo(pool: ApiPool) -> ConversationRepository:
    """Repositorio de conversaciones."""
    return ConversationRepository(pool)


def get_document_service(
    pool: ApiPool, settings: Annotated[Settings, Depends(get_settings)]
) -> DocumentService:
    """Servicio de la base de conocimiento."""
    return DocumentService(
        pool, uploads_dir=settings.resolved_uploads_dir, max_upload_mb=settings.max_upload_mb
    )


def get_chat_service(request: Request) -> ChatService:
    """Servicio de chat compartido; no existe si el backend arrancó sin clave de Gemini."""
    chat: ChatService | None = request.app.state.chat
    if chat is None:
        raise ChatUnavailableError("El chat no está disponible: falta configurar GEMINI_API_KEY.")
    return chat


async def get_request_context(
    workspace_id: UUID,
    x_user_role: Annotated[str, Header(alias="X-User-Role")],
    workspaces: Annotated[WorkspaceRepository, Depends(get_workspace_repo)],
) -> RequestContext:
    """Valida el workspace del path y el rol del header.

    MOCK EXPLÍCITO DE IDENTIDAD (C10): confía en lo que envía el cliente. Es el único punto a
    reemplazar por autenticación real (por ejemplo, claims de un JWT verificado).
    """
    workspace = await workspaces.get_by_id(workspace_id)
    if workspace is None:
        raise WorkspaceNotFoundError("El workspace no existe.")
    for role in await workspaces.list_roles(workspace_id):
        if role.key == x_user_role:
            return RequestContext(workspace=workspace, role=role)
    raise InvalidRoleError(f"El rol '{x_user_role}' no existe en el workspace.")


Context = Annotated[RequestContext, Depends(get_request_context)]
