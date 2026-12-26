"""Alta de documentos: validación, almacenamiento y encolado de la ingesta."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

from copiloto.db.pool import AsyncPool
from copiloto.domain.models import DocumentRecord
from copiloto.ingestion.pipeline import stage_document_for_ingestion


class DocumentService:
    """Punto de entrada único para subir documentos (seed y, desde la Fase 7, la API)."""

    # TODO(fase-7): exigir can_manage_kb y agregar edición de permisos, borrado y reindex

    def __init__(self, api_pool: AsyncPool, *, uploads_dir: Path, max_upload_mb: int = 20) -> None:
        self._api_pool = api_pool
        self._uploads_dir = uploads_dir
        self._max_upload_mb = max_upload_mb

    async def upload(
        self,
        *,
        workspace_id: UUID,
        actor_role: str,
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
        document, _ = await stage_document_for_ingestion(
            api_pool=self._api_pool,
            workspace_id=workspace_id,
            actor_role=actor_role,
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
