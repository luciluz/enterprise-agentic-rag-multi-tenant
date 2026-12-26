"""Base de conocimiento: alta, consulta, edición de permisos, borrado y reindexado."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from copiloto.db.pool import AsyncPool
from copiloto.domain.context import RequestContext
from copiloto.domain.errors import DocumentNotFoundError, PermissionDeniedError
from copiloto.domain.models import DocumentRecord, RetrievedChunk
from copiloto.ingestion.pipeline import (
    locate_original,
    resolve_allowed_roles,
    stage_document_for_ingestion,
)
from copiloto.repositories.chunks import ChunkRepository
from copiloto.repositories.documents import DocumentRepository
from copiloto.repositories.workspaces import WorkspaceRepository

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DocumentView:
    """Ventana de fragmentos de un documento para el Source Inspector."""

    document: DocumentRecord
    chunks: list[RetrievedChunk]
    has_before: bool
    has_after: bool


def require_kb_admin(ctx: RequestContext) -> None:
    """Exige can_manage_kb. Va antes de buscar el recurso, para no revelar si existe."""
    if not ctx.role.can_manage_kb:
        raise PermissionDeniedError("Tu rol no puede administrar la base de conocimiento.")


class DocumentService:
    """Punto de entrada único a los documentos para la API y el seed."""

    def __init__(self, api_pool: AsyncPool, *, uploads_dir: Path, max_upload_mb: int = 20) -> None:
        self._api_pool = api_pool
        self._uploads_dir = uploads_dir
        self._max_upload_mb = max_upload_mb
        self._documents = DocumentRepository(api_pool)
        self._chunks = ChunkRepository(api_pool)

    @property
    def max_upload_bytes(self) -> int:
        """Tamaño máximo aceptado por archivo."""
        return self._max_upload_mb * 1024 * 1024

    async def upload(
        self,
        ctx: RequestContext,
        *,
        filename: str,
        data: bytes,
        category: str,
        allowed_roles: Sequence[str],
        title: str | None = None,
        slug: str | None = None,
        confidentiality: str = "internal",
        summary: str = "",
    ) -> DocumentRecord:
        """Guarda el archivo y encola su ingesta.

        ``allowed_roles`` se completa siempre con los roles ``can_manage_kb`` (§2.3), de modo que
        el administrador ve todos los documentos sin saltear RLS.
        """
        require_kb_admin(ctx)
        document, _ = await stage_document_for_ingestion(
            api_pool=self._api_pool,
            workspace_id=ctx.workspace.id,
            actor_role=ctx.role.key,
            filename=filename,
            data=data,
            category=category,
            requested_roles=allowed_roles,
            uploads_dir=self._uploads_dir,
            max_upload_mb=self._max_upload_mb,
            title=title,
            slug=slug,
            confidentiality=confidentiality,
            summary=summary,
        )
        return document

    async def list_visible(self, ctx: RequestContext) -> list[DocumentRecord]:
        """Documentos visibles para el rol, en cualquier estado."""
        return await self._documents.list_visible(ctx.scope)

    async def update(
        self,
        ctx: RequestContext,
        document_id: UUID,
        *,
        category: str | None = None,
        allowed_roles: Sequence[str] | None = None,
        confidentiality: str | None = None,
    ) -> DocumentRecord:
        """Edita los campos indicados; los permisos rigen de inmediato también en los chunks."""
        require_kb_admin(ctx)
        roles: list[str] | None = None
        if allowed_roles is not None:
            defined = await WorkspaceRepository(self._api_pool).list_roles(ctx.workspace.id)
            roles = resolve_allowed_roles(allowed_roles, defined)
        return await self._documents.update_metadata(
            ctx.scope,
            document_id,
            category=category,
            allowed_roles=roles,
            confidentiality=confidentiality,
        )

    async def delete(self, ctx: RequestContext, document_id: UUID) -> None:
        """Borra el documento, sus chunks y, tras el commit, el archivo original."""
        require_kb_admin(ctx)
        storage_path = await self._documents.delete(ctx.scope, document_id)
        try:
            locate_original(storage_path, self._uploads_dir).unlink(missing_ok=True)
        except OSError:
            logger.exception("No se pudo borrar el archivo del documento %s", document_id)

    async def reindex(self, ctx: RequestContext, document_id: UUID) -> DocumentRecord:
        """Reencola la ingesta del documento."""
        require_kb_admin(ctx)
        await self._documents.reindex(ctx.scope, document_id)
        return await self._get(ctx, document_id)

    async def original_file(
        self, ctx: RequestContext, document_id: UUID
    ) -> tuple[DocumentRecord, Path]:
        """Devuelve el documento y la ruta de su archivo original."""
        document = await self._get(ctx, document_id)
        path = locate_original(document.storage_path, self._uploads_dir)
        if not path.is_file():
            logger.error("Falta en disco el archivo del documento %s", document_id)
            raise DocumentNotFoundError(f"El archivo del documento {document_id} no existe.")
        return document, path

    async def view(
        self, ctx: RequestContext, document_id: UUID, *, focus_chunk: int | None, window: int
    ) -> DocumentView:
        """Ventana de `window` fragmentos a cada lado del foco (o el comienzo, si no hay foco)."""
        document = await self._get(ctx, document_id)
        center = 0
        if focus_chunk is not None:
            focus = (await self._chunks.get_visible(ctx.scope, [focus_chunk])).get(focus_chunk)
            if focus is None or focus.document_id != document_id:
                raise DocumentNotFoundError(f"El fragmento {focus_chunk} no está disponible.")
            center = focus.chunk_index

        # Se pide uno de más por lado para saber si hay contexto anterior y siguiente.
        first, last = center - window, center + window
        found = await self._chunks.by_index(ctx.scope, document_id, first - 1, last + 1)
        return DocumentView(
            document=document,
            chunks=[c for c in found if first <= c.chunk_index <= last],
            has_before=any(c.chunk_index < first for c in found),
            has_after=any(c.chunk_index > last for c in found),
        )

    async def _get(self, ctx: RequestContext, document_id: UUID) -> DocumentRecord:
        document = await self._documents.get_by_id(ctx.scope, document_id)
        if document is None:
            raise DocumentNotFoundError(f"Documento {document_id} no encontrado.")
        return document
