"""Interfaz de línea de comandos (CLI) de Copiloto Interno."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

import typer

from copiloto.db.migrate import apply_migrations
from copiloto.db.pool import DatabasePools
from copiloto.domain.errors import CopilotoError
from copiloto.ingestion.pipeline import IngestionPipeline, stage_document_for_ingestion
from copiloto.ingestion.worker import IngestionWorker
from copiloto.llm.protocol import Embedder
from copiloto.llm.rate_limit import AsyncTokenBucket
from copiloto.repositories.documents import DocumentRepository
from copiloto.repositories.embedding_cache import EmbeddingCacheRepository
from copiloto.repositories.workspaces import WorkspaceRepository
from copiloto.retrieval.embeddings import CachedEmbedder, FakeEmbedder, GeminiEmbedder
from copiloto.settings import MIGRATIONS_DIR, Settings

app = typer.Typer(
    name="copiloto",
    help="CLI administrativo de Copiloto Interno.",
    no_args_is_help=True,
)


@app.callback()
def main() -> None:
    """Punto de entrada raíz para los subcomandos de Copiloto Interno."""


@app.command()
def migrate(
    directory: Annotated[
        Path,
        typer.Option(
            "--dir",
            help="Directorio con los archivos SQL numerados de migración.",
        ),
    ] = MIGRATIONS_DIR,
    test: Annotated[
        bool,
        typer.Option(
            "--test",
            help="Aplicar migraciones sobre la base de integración (POSTGRES_TEST_DB).",
        ),
    ] = False,
) -> None:
    """Aplica las migraciones SQL pendientes usando el rol app_owner."""
    settings = Settings()
    dsn = settings.dsn("owner", test=test)
    applied = asyncio.run(apply_migrations(dsn, directory))
    if applied:
        typer.echo(f"Migraciones aplicadas ({len(applied)}): {', '.join(applied)}")
    else:
        typer.echo("No hay migraciones pendientes. El esquema está al día.")


def _build_cli_embedder(
    settings: Settings,
    cache_repo: EmbeddingCacheRepository,
    *,
    use_fake: bool,
) -> Embedder:
    if use_fake:
        return CachedEmbedder(FakeEmbedder(), cache_repo)

    if not settings.has_api_key or settings.gemini_api_key is None:
        raise CopilotoError(
            "Falta GEMINI_API_KEY en el entorno o .env "
            "(o pasá --fake-embedder para pruebas offline)."
        )

    limiter = AsyncTokenBucket(settings.embed_rpm)
    gemini = GeminiEmbedder(
        api_key=settings.gemini_api_key.get_secret_value(),
        model_id=settings.gemini_embed_model,
        dim=768,
        batch_size=settings.embed_batch_size,
        rate_limiter=limiter,
    )
    return CachedEmbedder(gemini, cache_repo)


@app.command()
def ingest(
    workspace_slug: Annotated[str, typer.Argument(help="Slug del workspace destino.")],
    path: Annotated[
        Path,
        typer.Argument(
            exists=True,
            file_okay=True,
            dir_okay=False,
            readable=True,
            help="Ruta al archivo PDF, DOCX, MD o TXT.",
        ),
    ],
    category: Annotated[
        str,
        typer.Option("--category", help="Categoría documental (ej. comercial, logistica)."),
    ],
    roles: Annotated[
        str,
        typer.Option(
            "--roles", help="Roles permitidos separados por coma (ej. vendedor,direccion)."
        ),
    ],
    title: Annotated[
        str | None,
        typer.Option("--title", help="Título legible del documento (opcional)."),
    ] = None,
    confidentiality: Annotated[
        str,
        typer.Option("--confidentiality", help="Nivel: public, internal o confidential."),
    ] = "internal",
    fake_embedder: Annotated[
        bool,
        typer.Option("--fake-embedder", help="Usar FakeEmbedder determinista sin llamar a Gemini."),
    ] = False,
) -> None:
    """Ingesta un archivo dentro de un workspace ejecutando el pipeline en el mismo proceso."""
    requested_roles = [r.strip() for r in roles.split(",") if r.strip()]
    if not requested_roles:
        typer.secho("Debés indicar al menos un rol en --roles.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)

    settings = Settings()

    async def _run() -> None:
        pools = DatabasePools.from_settings(settings)
        await pools.open()
        try:
            ws_repo = WorkspaceRepository(pools.api)
            workspace = await ws_repo.get_by_slug(workspace_slug)
            if workspace is None:
                raise CopilotoError(f"No existe el workspace '{workspace_slug}'.")

            ws_roles = await ws_repo.list_roles(workspace.id)
            admin_roles = [r.key for r in ws_roles if r.can_manage_kb]
            actor_role = admin_roles[0] if admin_roles else requested_roles[0]

            embedder = _build_cli_embedder(
                settings,
                EmbeddingCacheRepository(pools.worker),
                use_fake=fake_embedder,
            )

            doc, _ = await stage_document_for_ingestion(
                api_pool=pools.api,
                workspace_id=workspace.id,
                actor_role=actor_role,
                filename=path.name,
                data=path.read_bytes(),
                category=category,
                requested_roles=requested_roles,
                uploads_dir=settings.resolved_uploads_dir,
                max_upload_mb=settings.max_upload_mb,
                title=title,
                confidentiality=confidentiality,
            )

            pipeline = IngestionPipeline(
                pools.worker,
                embedder,
                base_dir=settings.resolved_uploads_dir,
            )
            worker = IngestionWorker(pools.worker, pipeline, poll_interval_s=0.1)
            await worker.run_until_idle(timeout_s=180.0)

            final_doc = await DocumentRepository(pools.api, pools.worker).get_for_worker(
                workspace.id,
                doc.id,
            )
            if final_doc is None or final_doc.status != "ready":
                err_detail = final_doc.error if final_doc else "documento desaparecido"
                raise CopilotoError(f"La ingesta falló: {err_detail}")

            typer.echo(
                f"Documento '{final_doc.slug}' listo: {final_doc.chunk_count} chunks "
                f"(workspace={workspace.slug}, roles={','.join(final_doc.allowed_roles)})."
            )
        finally:
            await pools.close()

    try:
        asyncio.run(_run())
    except CopilotoError as exc:
        typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
