"""Repositorio de documentos con doble filtro (WHERE explícito + PostgreSQL RLS)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import psycopg

from copiloto.db.pool import AsyncPool
from copiloto.db.session import scoped
from copiloto.domain.context import TenantScope
from copiloto.domain.errors import DocumentNotFoundError, DuplicateDocumentError
from copiloto.domain.models import DocumentRecord

_DOC_COLUMNS = """
    id, workspace_id, slug, title, category, allowed_roles, confidentiality,
    source_filename, mime_type, file_sha256, storage_path, status,
    page_count, summary, outline, content_md, error, chunk_count,
    created_at, updated_at
"""


def _row_to_document(row: tuple[Any, ...]) -> DocumentRecord:
    outline_val = row[14]
    outline_list: list[dict[str, Any]] = outline_val if isinstance(outline_val, list) else []
    return DocumentRecord(
        id=row[0],
        workspace_id=row[1],
        slug=str(row[2]),
        title=str(row[3]),
        category=str(row[4]),
        allowed_roles=[str(r) for r in row[5]],
        confidentiality=str(row[6]),
        source_filename=str(row[7]),
        mime_type=str(row[8]),
        file_sha256=str(row[9]),
        storage_path=str(row[10]),
        status=str(row[11]),
        page_count=int(row[12]) if row[12] is not None else None,
        summary=str(row[13] or ""),
        outline=outline_list,
        content_md=str(row[15]) if row[15] is not None else None,
        error=str(row[16]) if row[16] is not None else None,
        chunk_count=int(row[17] or 0),
        created_at=row[18],
        updated_at=row[19],
    )


class DocumentRepository:
    """Acceso a la tabla documents para flujos de API (app_api) y worker (app_worker)."""

    def __init__(self, api_pool: AsyncPool, worker_pool: AsyncPool | None = None) -> None:
        self._api_pool = api_pool
        self._worker_pool = worker_pool or api_pool

    async def slug_exists(self, scope: TenantScope, slug: str) -> bool:
        """Verifica si ya existe un documento visible con ese slug en el workspace."""
        roles = [scope.role] if scope.role else []
        async with scoped(self._api_pool, scope) as conn, conn.cursor() as cur:
            await cur.execute(
                """
                SELECT 1
                FROM documents
                WHERE workspace_id = %s
                  AND allowed_roles && %s::text[]
                  AND slug = %s
                """,
                (scope.workspace_id, roles, slug),
            )
            return (await cur.fetchone()) is not None

    async def create_with_job(
        self,
        scope: TenantScope,
        *,
        document_id: UUID,
        slug: str,
        title: str,
        category: str,
        allowed_roles: list[str],
        confidentiality: str,
        source_filename: str,
        mime_type: str,
        file_sha256: str,
        storage_path: str,
        summary: str = "",
    ) -> tuple[DocumentRecord, int]:
        """Inserta un documento pending y encola su ingestion_job en la misma transacción."""
        try:
            async with scoped(self._api_pool, scope) as conn, conn.cursor() as cur:
                await cur.execute(
                    f"""
                    INSERT INTO documents (
                      id, workspace_id, slug, title, category, allowed_roles,
                      confidentiality, source_filename, mime_type, file_sha256,
                      storage_path, summary, status
                    ) VALUES (
                      %s, %s, %s, %s, %s, %s,
                      %s, %s, %s, %s,
                      %s, %s, 'pending'
                    )
                    RETURNING {_DOC_COLUMNS}
                    """,
                    (
                        document_id,
                        scope.workspace_id,
                        slug,
                        title,
                        category,
                        allowed_roles,
                        confidentiality,
                        source_filename,
                        mime_type,
                        file_sha256,
                        storage_path,
                        summary,
                    ),
                )
                doc_row = await cur.fetchone()
                assert doc_row is not None

                await cur.execute(
                    """
                    INSERT INTO ingestion_jobs (workspace_id, document_id, status)
                    VALUES (%s, %s, 'pending')
                    RETURNING id
                    """,
                    (scope.workspace_id, document_id),
                )
                job_row = await cur.fetchone()
                assert job_row is not None
        except psycopg.errors.UniqueViolation as exc:
            constraint = exc.diag.constraint_name or ""
            if "sha256" in constraint or "file_sha256" in str(exc):
                raise DuplicateDocumentError(
                    f"El archivo con hash {file_sha256[:12]}… ya existe en este workspace."
                ) from exc
            raise

        return _row_to_document(doc_row), int(job_row[0])

    async def reindex(self, scope: TenantScope, document_id: UUID) -> int:
        """Vuelve un documento visible a estado pending y encola un nuevo job de ingesta."""
        roles = [scope.role] if scope.role else []
        async with scoped(self._api_pool, scope) as conn, conn.cursor() as cur:
            await cur.execute(
                """
                UPDATE documents
                SET status = 'pending',
                    error = NULL,
                    updated_at = now()
                WHERE workspace_id = %s
                  AND allowed_roles && %s::text[]
                  AND id = %s
                RETURNING id
                """,
                (scope.workspace_id, roles, document_id),
            )
            updated = await cur.fetchone()
            if updated is None:
                raise DocumentNotFoundError(f"Documento {document_id} no encontrado.")

            await cur.execute(
                """
                INSERT INTO ingestion_jobs (workspace_id, document_id, status)
                VALUES (%s, %s, 'pending')
                RETURNING id
                """,
                (scope.workspace_id, document_id),
            )
            job_row = await cur.fetchone()
            assert job_row is not None
            return int(job_row[0])

    async def get_by_id(self, scope: TenantScope, document_id: UUID) -> DocumentRecord | None:
        """Recupera un documento filtrando explícitamente por tenant y rol además de RLS."""
        roles = [scope.role] if scope.role else []
        async with scoped(self._api_pool, scope) as conn, conn.cursor() as cur:
            await cur.execute(
                f"""
                SELECT {_DOC_COLUMNS}
                FROM documents
                WHERE workspace_id = %s
                  AND allowed_roles && %s::text[]
                  AND id = %s
                """,
                (scope.workspace_id, roles, document_id),
            )
            row = await cur.fetchone()
        return _row_to_document(row) if row is not None else None

    async def list_ready(self, scope: TenantScope) -> list[DocumentRecord]:
        """Lista los documentos consultables para el rol, sin cargar `content_md`."""
        return await self._list(scope, status="ready")

    async def list_visible(self, scope: TenantScope) -> list[DocumentRecord]:
        """Lista los documentos visibles para el rol en cualquier estado, sin `content_md`."""
        return await self._list(scope, status=None)

    async def _list(self, scope: TenantScope, *, status: str | None) -> list[DocumentRecord]:
        roles = [scope.role] if scope.role else []
        columns = _DOC_COLUMNS.replace("content_md", "NULL AS content_md")
        async with scoped(self._api_pool, scope) as conn, conn.cursor() as cur:
            await cur.execute(
                f"""
                SELECT {columns}
                FROM documents
                WHERE workspace_id = %(ws)s
                  AND allowed_roles && %(roles)s::text[]
                  AND (%(status)s::text IS NULL OR status = %(status)s::text)
                ORDER BY category, slug
                """,
                {"ws": scope.workspace_id, "roles": roles, "status": status},
            )
            rows = await cur.fetchall()
        return [_row_to_document(row) for row in rows]

    async def update_metadata(
        self,
        scope: TenantScope,
        document_id: UUID,
        *,
        category: str | None,
        allowed_roles: list[str] | None,
        confidentiality: str | None,
    ) -> DocumentRecord:
        """Actualiza los campos indicados; un trigger propaga roles y categoría a los chunks."""
        roles = [scope.role] if scope.role else []
        async with scoped(self._api_pool, scope) as conn, conn.cursor() as cur:
            await cur.execute(
                f"""
                UPDATE documents
                SET category = COALESCE(%s, category),
                    allowed_roles = COALESCE(%s::text[], allowed_roles),
                    confidentiality = COALESCE(%s, confidentiality),
                    updated_at = now()
                WHERE workspace_id = %s
                  AND allowed_roles && %s::text[]
                  AND id = %s
                RETURNING {_DOC_COLUMNS}
                """,
                (category, allowed_roles, confidentiality, scope.workspace_id, roles, document_id),
            )
            row = await cur.fetchone()
        if row is None:
            raise DocumentNotFoundError(f"Documento {document_id} no encontrado.")
        return _row_to_document(row)

    async def delete(self, scope: TenantScope, document_id: UUID) -> str:
        """Borra el documento (chunks y jobs caen en cascada) y devuelve la ruta de su archivo."""
        roles = [scope.role] if scope.role else []
        async with scoped(self._api_pool, scope) as conn, conn.cursor() as cur:
            await cur.execute(
                """
                DELETE FROM documents
                WHERE workspace_id = %s
                  AND allowed_roles && %s::text[]
                  AND id = %s
                RETURNING storage_path
                """,
                (scope.workspace_id, roles, document_id),
            )
            row = await cur.fetchone()
        if row is None:
            raise DocumentNotFoundError(f"Documento {document_id} no encontrado.")
        return str(row[0])

    async def get_for_worker(self, workspace_id: UUID, document_id: UUID) -> DocumentRecord | None:
        """Recupera un documento desde app_worker (scope de tenant sin restricción de rol)."""
        worker_scope = TenantScope(workspace_id=workspace_id, role=None)
        async with scoped(self._worker_pool, worker_scope) as conn, conn.cursor() as cur:
            await cur.execute(
                f"""
                SELECT {_DOC_COLUMNS}
                FROM documents
                WHERE workspace_id = %s
                  AND id = %s
                """,
                (workspace_id, document_id),
            )
            row = await cur.fetchone()
        return _row_to_document(row) if row is not None else None

    async def mark_processing(self, workspace_id: UUID, document_id: UUID) -> None:
        """Actualiza el estado del documento a processing al comenzar la ingesta."""
        worker_scope = TenantScope(workspace_id=workspace_id, role=None)
        async with scoped(self._worker_pool, worker_scope) as conn:
            await conn.execute(
                """
                UPDATE documents
                SET status = 'processing',
                    error = NULL,
                    updated_at = now()
                WHERE workspace_id = %s
                  AND id = %s
                """,
                (workspace_id, document_id),
            )

    async def mark_failed(self, workspace_id: UUID, document_id: UUID, error: str) -> None:
        """Marca el documento como failed registrando el detalle del último error."""
        worker_scope = TenantScope(workspace_id=workspace_id, role=None)
        async with scoped(self._worker_pool, worker_scope) as conn:
            await conn.execute(
                """
                UPDATE documents
                SET status = 'failed',
                    error = %s,
                    updated_at = now()
                WHERE workspace_id = %s
                  AND id = %s
                """,
                (error, workspace_id, document_id),
            )
