"""Base de conocimiento del workspace."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse

from copiloto.api.deps import Context, get_document_service
from copiloto.api.schemas import (
    Category,
    Confidentiality,
    DocumentOut,
    DocumentPatch,
    DocumentViewOut,
)
from copiloto.services.documents import DocumentService, require_kb_admin

router = APIRouter(prefix="/workspaces/{workspace_id}/documents", tags=["documents"])

Service = Annotated[DocumentService, Depends(get_document_service)]


@router.get("")
async def list_documents(ctx: Context, service: Service) -> list[DocumentOut]:
    """Documentos visibles para el rol."""
    return [DocumentOut.build(d, ctx) for d in await service.list_visible(ctx)]


@router.post("", status_code=202)
async def upload_document(
    ctx: Context,
    service: Service,
    file: Annotated[UploadFile, File()],
    category: Annotated[Category, Form()],
    allowed_roles: Annotated[list[str] | None, Form()] = None,
    title: Annotated[str | None, Form(max_length=200)] = None,
    confidentiality: Annotated[Confidentiality, Form()] = "internal",
) -> DocumentOut:
    """Guarda el archivo y encola su ingesta; el progreso se consulta en el listado."""
    require_kb_admin(ctx)
    document = await service.upload(
        ctx,
        filename=file.filename or "documento",
        # Un byte de más alcanza para rechazarlo sin cargar en memoria un archivo enorme.
        data=await file.read(service.max_upload_bytes + 1),
        category=category,
        allowed_roles=allowed_roles or [],
        title=title,
        confidentiality=confidentiality,
    )
    return DocumentOut.build(document, ctx)


@router.patch("/{document_id}")
async def update_document(
    ctx: Context, service: Service, document_id: UUID, body: DocumentPatch
) -> DocumentOut:
    """Edita categoría, roles o confidencialidad."""
    document = await service.update(
        ctx,
        document_id,
        category=body.category,
        allowed_roles=body.allowed_roles,
        confidentiality=body.confidentiality,
    )
    return DocumentOut.build(document, ctx)


@router.delete("/{document_id}", status_code=204)
async def delete_document(ctx: Context, service: Service, document_id: UUID) -> None:
    """Borra el documento, sus fragmentos y el archivo."""
    await service.delete(ctx, document_id)


@router.post("/{document_id}/reindex", status_code=202)
async def reindex_document(ctx: Context, service: Service, document_id: UUID) -> DocumentOut:
    """Reencola la ingesta."""
    return DocumentOut.build(await service.reindex(ctx, document_id), ctx)


@router.get("/{document_id}/view")
async def view_document(
    ctx: Context,
    service: Service,
    document_id: UUID,
    focus_chunk: Annotated[int | None, Query(ge=1, lt=2**63)] = None,
    window: Annotated[int, Query(ge=0, le=50)] = 3,
) -> DocumentViewOut:
    """Texto extraído alrededor de un fragmento, para el Source Inspector."""
    view = await service.view(ctx, document_id, focus_chunk=focus_chunk, window=window)
    return DocumentViewOut.build(view, ctx, focus_chunk)


@router.get("/{document_id}/file", response_class=FileResponse)
async def download_document(ctx: Context, service: Service, document_id: UUID) -> FileResponse:
    """Archivo original, para abrirlo en el navegador."""
    document, path = await service.original_file(ctx, document_id)
    return FileResponse(
        path,
        media_type=document.mime_type,
        filename=document.source_filename,
        content_disposition_type="inline",
        headers={"X-Content-Type-Options": "nosniff"},
    )
