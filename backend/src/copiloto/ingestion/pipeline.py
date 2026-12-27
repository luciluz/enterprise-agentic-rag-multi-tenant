"""Orquestador del pipeline de ingesta: parseo, normalización, chunking, embeddings y escritura."""

from __future__ import annotations

import asyncio
import hashlib
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

import psycopg

from copiloto.db.pool import AsyncPool
from copiloto.domain.context import TenantScope
from copiloto.domain.errors import (
    DocumentNotFoundError,
    DocumentParseError,
    InvalidRoleError,
    PayloadTooLargeError,
)
from copiloto.domain.models import DocumentRecord, OutlineItem, RoleRecord
from copiloto.ingestion.chunker import ChunkDraft, StructureAwareChunker
from copiloto.ingestion.normalizer import normalize_document
from copiloto.ingestion.outline import build_outline, deterministic_summary
from copiloto.ingestion.parsers.base import detect_mime_type, get_parser
from copiloto.llm.protocol import Embedder
from copiloto.repositories.chunks import ChunkRepository
from copiloto.repositories.documents import DocumentRepository
from copiloto.repositories.workspaces import WorkspaceRepository


@dataclass(frozen=True, slots=True)
class IngestionResult:
    """Resumen devuelto al completar el procesamiento de un documento."""

    document_id: UUID
    workspace_id: UUID
    chunk_count: int
    page_count: int | None


def slugify(value: str) -> str:
    """Convierte un título o nombre de archivo en un slug ASCII limpio."""
    decomposed = unicodedata.normalize("NFKD", value.lower())
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_only).strip("-")
    return slug[:64].rstrip("-") or "documento"


def _extension_for_mime(mime_type: str, original_filename: str) -> str:
    suffix = Path(original_filename).suffix.lower()
    if suffix in {".pdf", ".docx", ".md", ".markdown", ".txt"}:
        return ".md" if suffix == ".markdown" else suffix
    mapping = {
        "application/pdf": ".pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
        "text/markdown": ".md",
        "text/plain": ".txt",
    }
    return mapping.get(mime_type, ".bin")


def resolve_allowed_roles(requested: Sequence[str], defined: Sequence[RoleRecord]) -> list[str]:
    """Valida los roles pedidos y agrega siempre los que tienen can_manage_kb.

    Así quien administra la base ve todos los documentos sin saltear RLS.
    """
    valid_keys = {r.key for r in defined}
    unknown = [r for r in requested if r not in valid_keys]
    if unknown:
        raise InvalidRoleError(f"Roles inexistentes en el workspace: {', '.join(unknown)}")
    merged = list(dict.fromkeys([*requested, *(r.key for r in defined if r.can_manage_kb)]))
    if not merged:
        raise InvalidRoleError("El documento debe tener al menos un rol permitido.")
    return merged


async def stage_document_for_ingestion(
    *,
    api_pool: AsyncPool,
    workspace_id: UUID,
    actor_role: str,
    filename: str,
    data: bytes,
    category: str,
    requested_roles: Sequence[str],
    uploads_dir: Path,
    max_upload_mb: int = 20,
    title: str | None = None,
    slug: str | None = None,
    confidentiality: str = "internal",
    summary: str = "",
) -> tuple[DocumentRecord, int]:
    """Valida el archivo, lo guarda en disco, agrega los roles admin y encola su ingestion_job."""
    max_bytes = max_upload_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise PayloadTooLargeError(f"El archivo supera el máximo permitido de {max_upload_mb} MB.")

    mime_type = detect_mime_type(data, filename)
    file_sha256 = hashlib.sha256(data).hexdigest()

    ws_repo = WorkspaceRepository(api_pool)
    defined_roles = await ws_repo.list_roles(workspace_id)
    if actor_role not in {r.key for r in defined_roles}:
        raise InvalidRoleError(f"El rol '{actor_role}' no existe en el workspace.")
    merged_roles = resolve_allowed_roles(requested_roles, defined_roles)

    resolved_title = (title or Path(filename).stem).strip() or Path(filename).name
    base_slug = slugify(slug or resolved_title)

    document_id = uuid4()
    ext = _extension_for_mime(mime_type, filename)
    target_dir = uploads_dir / str(workspace_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / f"{document_id}{ext}"
    target_path.write_bytes(data)

    doc_repo = DocumentRepository(api_pool)
    scope = TenantScope(workspace_id=workspace_id, role=actor_role)

    candidate_slug = base_slug
    attempt = 1
    try:
        while True:
            try:
                return await doc_repo.create_with_job(
                    scope,
                    document_id=document_id,
                    slug=candidate_slug,
                    title=resolved_title,
                    category=category.strip(),
                    allowed_roles=merged_roles,
                    confidentiality=confidentiality,
                    source_filename=filename,
                    mime_type=mime_type,
                    file_sha256=file_sha256,
                    storage_path=str(target_path),
                    summary=summary,
                )
            except psycopg.errors.UniqueViolation as exc:
                constraint = exc.diag.constraint_name or ""
                if "slug" in constraint and attempt < 50:
                    attempt += 1
                    candidate_slug = f"{base_slug}-{attempt}"
                    continue
                raise
    except Exception:
        target_path.unlink(missing_ok=True)
        raise


def locate_original(storage_path: str, uploads_dir: Path | None) -> Path:
    """Ubica el archivo original aunque la raíz de uploads haya cambiado.

    La DB guarda la ruta absoluta del proceso que lo subió, y el mismo volumen se ve como
    ``./data/uploads`` en el host y ``/app/data/uploads`` en el contenedor.
    """
    path = Path(storage_path)
    if uploads_dir is None or path.exists():
        return path
    return uploads_dir / path.parent.name / path.name


@dataclass(frozen=True, slots=True)
class _PreparedDocument:
    content_md: str
    drafts: list[ChunkDraft]
    outline: list[OutlineItem]
    summary: str
    page_count: int | None


class IngestionPipeline:
    """Procesa un documento almacenado hasta dejar sus chunks vectorizados y estado ready."""

    def __init__(
        self,
        worker_pool: AsyncPool,
        embedder: Embedder,
        *,
        chunker: StructureAwareChunker | None = None,
        base_dir: Path | None = None,
    ) -> None:
        self._worker_pool = worker_pool
        self._embedder = embedder
        self._chunker = chunker or StructureAwareChunker()
        self._base_dir = base_dir
        self._docs = DocumentRepository(worker_pool, worker_pool)
        self._chunks = ChunkRepository(worker_pool, worker_pool)

    async def process(self, document_id: UUID, workspace_id: UUID) -> IngestionResult:
        """Ejecuta el pipeline completo sobre un documento de forma idempotente."""
        doc = await self._docs.get_for_worker(workspace_id, document_id)
        if doc is None:
            raise DocumentNotFoundError(
                f"Documento {document_id} no encontrado en el workspace {workspace_id}"
            )

        await self._docs.mark_processing(workspace_id, document_id)

        # El parseo es CPU puro y convive con el API: en el event loop frenaría los SSE abiertos.
        prepared = await asyncio.to_thread(self._prepare, doc)
        vectors = await self._embedder.embed_documents([d.embed_text for d in prepared.drafts])

        chunk_count = await self._chunks.replace_for_document_and_mark_ready(
            workspace_id=workspace_id,
            document_id=document_id,
            content_md=prepared.content_md,
            page_count=prepared.page_count,
            summary=prepared.summary,
            outline=prepared.outline,
            drafts=prepared.drafts,
            embeddings=vectors,
            embedding_model=self._embedder.model_id,
        )

        return IngestionResult(
            document_id=document_id,
            workspace_id=workspace_id,
            chunk_count=chunk_count,
            page_count=prepared.page_count,
        )

    def _prepare(self, doc: DocumentRecord) -> _PreparedDocument:
        file_path = locate_original(doc.storage_path, self._base_dir)
        try:
            raw_bytes = file_path.read_bytes()
        except OSError as exc:
            raise DocumentParseError(
                f"No se pudo leer el archivo almacenado en '{file_path}': {exc}"
            ) from exc

        parser = get_parser(doc.mime_type)
        parsed = parser.parse(raw_bytes, doc.source_filename)
        normalized = normalize_document(parsed)

        outline = build_outline(normalized)
        summary = doc.summary.strip() or deterministic_summary(normalized)
        content_md, drafts = self._chunker.chunk(normalized, doc.title)

        if not drafts:
            raise DocumentParseError("El documento no contiene contenido textual indexable.")

        return _PreparedDocument(
            content_md=content_md,
            drafts=drafts,
            outline=outline,
            summary=summary,
            page_count=normalized.page_count,
        )
