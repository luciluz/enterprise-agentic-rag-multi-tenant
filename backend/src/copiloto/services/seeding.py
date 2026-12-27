"""Carga de los workspaces demo desde seeds/ a través del pipeline real de ingesta."""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self

import psycopg
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from copiloto.db.pool import DatabasePools
from copiloto.domain.context import RequestContext
from copiloto.domain.errors import SeedError
from copiloto.ingestion.pipeline import IngestionPipeline
from copiloto.ingestion.worker import IngestionWorker
from copiloto.llm.protocol import Embedder
from copiloto.repositories.documents import DocumentRepository
from copiloto.repositories.workspaces import WorkspaceRepository
from copiloto.services.documents import DocumentService
from copiloto.services.workspaces import WorkspaceManifest, WorkspaceService, load_manifest


class SeedDocument(BaseModel):
    """Front-matter YAML de un documento de seeds/*/sources/."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    slug: str = Field(pattern=r"^[a-z0-9-]+$")
    title: str = Field(min_length=1)
    category: str = Field(min_length=1)
    allowed_roles: list[str] = Field(min_length=1)
    confidentiality: Literal["public", "internal", "confidential"]
    output_format: Literal["pdf", "docx", "md", "txt"]
    summary: str = Field(min_length=1)

    @property
    def filename(self) -> str:
        """Nombre del archivo generado por build_assets.py."""
        return f"{self.slug}.{self.output_format}"


class SeedWorkspace(BaseModel):
    """Workspace demo completo: manifiesto, documentos y carpeta de archivos generados."""

    model_config = ConfigDict(frozen=True)

    manifest: WorkspaceManifest
    documents: list[SeedDocument]
    files_dir: Path

    @model_validator(mode="after")
    def _check_documents(self) -> Self:
        valid = {r.key for r in self.manifest.roles}
        for doc in self.documents:
            unknown = sorted(set(doc.allowed_roles) - valid)
            if unknown:
                raise ValueError(f"'{doc.slug}' usa roles inexistentes: {', '.join(unknown)}")
            if not (self.files_dir / doc.filename).is_file():
                raise ValueError(f"falta '{doc.filename}': ejecutá make seed-assets")
        return self


@dataclass(frozen=True, slots=True)
class SeedResult:
    """Resultado de la carga de un workspace demo."""

    slug: str
    documents: int
    chunks: int
    skipped: bool = False


def load_seed_document(path: Path) -> SeedDocument:
    """Lee y valida el front-matter de un sources/*.md."""
    raw = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    end = raw.find("\n---\n", 4)
    if not raw.startswith("---\n") or end == -1:
        raise SeedError(f"Falta el front-matter en {path}")
    try:
        doc = SeedDocument.model_validate(yaml.safe_load(raw[4:end]))
    except (yaml.YAMLError, ValidationError) as exc:
        raise SeedError(f"Front-matter inválido en {path}: {exc}") from exc
    if doc.slug != path.stem:
        raise SeedError(f"El slug '{doc.slug}' no coincide con el archivo {path.name}")
    return doc


def load_seed_workspaces(seeds_dir: Path, only: str | None = None) -> list[SeedWorkspace]:
    """Carga todos los workspaces de seeds/ (o uno solo) ordenados por slug."""
    result: list[SeedWorkspace] = []
    for manifest_path in sorted(seeds_dir.glob("*/workspace.yaml")):
        manifest = load_manifest(manifest_path)
        if only is not None and manifest.slug != only:
            continue
        root = manifest_path.parent
        documents = [load_seed_document(p) for p in sorted((root / "sources").glob("*.md"))]
        try:
            result.append(
                SeedWorkspace(manifest=manifest, documents=documents, files_dir=root / "files")
            )
        except ValidationError as exc:
            raise SeedError(f"Seed inválido en {root}: {exc}") from exc
    if not result:
        raise SeedError(f"No hay workspaces de seed en {seeds_dir} (filtro: {only or 'ninguno'})")
    return result


class SeedService:
    """Recrea los workspaces demo.

    El borrado usa una conexión ``app_owner`` porque ``app_api`` no tiene DELETE sobre
    ``workspaces``; el resto pasa por los mismos servicios y roles que usa la aplicación.
    """

    def __init__(
        self,
        pools: DatabasePools,
        embedder: Embedder,
        *,
        owner_dsn: str,
        uploads_dir: Path,
        max_upload_mb: int = 20,
        timeout_s: float = 600.0,
    ) -> None:
        self._pools = pools
        self._embedder = embedder
        self._owner_dsn = owner_dsn
        self._uploads_dir = uploads_dir
        self._max_upload_mb = max_upload_mb
        self._timeout_s = timeout_s

    async def seed(self, seeds: Sequence[SeedWorkspace], *, reset: bool) -> list[SeedResult]:
        """Carga los workspaces; sin ``reset`` se saltean los que ya existen."""
        if reset:
            await self._delete_demo([s.manifest.slug for s in seeds])
        return [await self._seed_one(s) for s in seeds]

    async def _delete_demo(self, slugs: list[str]) -> None:
        async with await psycopg.AsyncConnection.connect(self._owner_dsn) as conn:
            cur = await conn.execute(
                "SELECT slug FROM workspaces WHERE slug = ANY(%s) AND NOT is_demo",
                (slugs,),
            )
            real = [str(row[0]) for row in await cur.fetchall()]
            if real:
                raise SeedError(f"No se borran workspaces que no son demo: {', '.join(real)}")
            cur = await conn.execute(
                "DELETE FROM workspaces WHERE slug = ANY(%s) AND is_demo RETURNING id",
                (slugs,),
            )
            deleted = [str(row[0]) for row in await cur.fetchall()]
        # Los archivos se eliminan recién después del commit del borrado
        for workspace_id in deleted:
            shutil.rmtree(self._uploads_dir / workspace_id, ignore_errors=True)

    async def _seed_one(self, seed: SeedWorkspace) -> SeedResult:
        manifest = seed.manifest
        if await WorkspaceRepository(self._pools.api).get_by_slug(manifest.slug) is not None:
            return SeedResult(slug=manifest.slug, documents=0, chunks=0, skipped=True)

        workspace = await WorkspaceService(self._pools.api).create_from_manifest(
            manifest, is_demo=True
        )
        roles = await WorkspaceRepository(self._pools.api).list_roles(workspace.id)
        admin = RequestContext(workspace, next(r for r in roles if r.key == manifest.admin_role))
        documents = DocumentService(
            self._pools.api,
            uploads_dir=self._uploads_dir,
            max_upload_mb=self._max_upload_mb,
        )
        document_ids = []
        for doc in seed.documents:
            record = await documents.upload(
                admin,
                filename=doc.filename,
                data=(seed.files_dir / doc.filename).read_bytes(),
                category=doc.category,
                allowed_roles=doc.allowed_roles,
                title=doc.title,
                slug=doc.slug,
                confidentiality=doc.confidentiality,
                summary=doc.summary,
            )
            document_ids.append(record.id)

        pipeline = IngestionPipeline(self._pools.worker, self._embedder, base_dir=self._uploads_dir)
        worker = IngestionWorker(self._pools.worker, pipeline, poll_interval_s=0.1)
        try:
            await worker.run_until_idle(timeout_s=self._timeout_s)
        except TimeoutError as exc:
            raise SeedError(
                f"La ingesta de '{manifest.slug}' superó los {self._timeout_s:.0f} s."
            ) from exc

        repo = DocumentRepository(self._pools.api, self._pools.worker)
        chunks = 0
        failures: list[str] = []
        for doc, document_id in zip(seed.documents, document_ids, strict=True):
            final = await repo.get_for_worker(workspace.id, document_id)
            if final is None or final.status != "ready":
                detail = (final.error or final.status) if final else "no existe"
                failures.append(f"{doc.slug} ({detail})")
            else:
                chunks += final.chunk_count
        if failures:
            raise SeedError(f"Documentos sin indexar en '{manifest.slug}': {'; '.join(failures)}")
        return SeedResult(slug=manifest.slug, documents=len(document_ids), chunks=chunks)
