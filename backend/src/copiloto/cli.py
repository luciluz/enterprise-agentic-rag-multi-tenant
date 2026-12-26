"""Interfaz de línea de comandos (CLI) de Copiloto Interno."""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

from copiloto.db.migrate import apply_migrations
from copiloto.db.pool import DatabasePools
from copiloto.domain.context import TenantScope
from copiloto.domain.errors import CopilotoError, InvalidRoleError, WorkspaceNotFoundError
from copiloto.domain.models import SearchFilters
from copiloto.evals.cases import load_cases
from copiloto.evals.retrieval_eval import evaluate_retrieval, render_report
from copiloto.ingestion.pipeline import IngestionPipeline, stage_document_for_ingestion
from copiloto.ingestion.worker import IngestionWorker
from copiloto.llm.protocol import Embedder
from copiloto.llm.rate_limit import AsyncTokenBucket
from copiloto.repositories.documents import DocumentRepository
from copiloto.repositories.embedding_cache import EmbeddingCacheRepository
from copiloto.repositories.workspaces import WorkspaceRepository
from copiloto.retrieval.embeddings import CachedEmbedder, FakeEmbedder, GeminiEmbedder
from copiloto.retrieval.hybrid import HybridSearcher
from copiloto.services.seeding import SeedService, load_seed_workspaces
from copiloto.settings import (
    EVAL_CASES_DIR,
    EVAL_REPORTS_DIR,
    MIGRATIONS_DIR,
    SEEDS_DIR,
    Settings,
)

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
            "--roles",
            help="Roles permitidos separados por coma (ej. vendedor,direccion).",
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
        typer.Option(
            "--fake-embedder",
            help="Usar FakeEmbedder determinista sin llamar a Gemini.",
        ),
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
                raise WorkspaceNotFoundError(f"No existe el workspace '{workspace_slug}'.")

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


@app.command()
def search(
    workspace_slug: Annotated[str, typer.Argument(help="Slug del workspace a consultar.")],
    query: Annotated[str, typer.Argument(help="Consulta en lenguaje natural o código.")],
    role: Annotated[str, typer.Option("--role", help="Rol del usuario en el workspace.")],
    category: Annotated[
        str | None,
        typer.Option("--category", help="Filtrar por categoría exacta."),
    ] = None,
    document: Annotated[
        str | None,
        typer.Option("--document", help="Filtrar por slug de documento."),
    ] = None,
    top_k: Annotated[
        int,
        typer.Option("--top-k", min=1, max=20, help="Cantidad máxima de fragmentos a devolver."),
    ] = 6,
    explain: Annotated[
        bool,
        typer.Option("--explain", help="Imprimir rankings por canal y detalle de fusión RRF."),
    ] = False,
    fake_embedder: Annotated[
        bool,
        typer.Option(
            "--fake-embedder",
            help="Usar FakeEmbedder determinista sin llamar a Gemini.",
        ),
    ] = False,
) -> None:
    """Ejecuta una búsqueda híbrida segura (vector + FTS + códigos con RRF) filtrada por rol."""
    settings = Settings()

    async def _run() -> None:
        pools = DatabasePools.from_settings(settings)
        await pools.open()
        try:
            ws_repo = WorkspaceRepository(pools.api)
            workspace = await ws_repo.get_by_slug(workspace_slug)
            if workspace is None:
                raise WorkspaceNotFoundError(f"No existe el workspace '{workspace_slug}'.")

            ws_roles = await ws_repo.list_roles(workspace.id)
            valid_roles = {r.key for r in ws_roles}
            if role not in valid_roles:
                raise InvalidRoleError(
                    f"El rol '{role}' no pertenece al workspace '{workspace_slug}' "
                    f"(válidos: {', '.join(sorted(valid_roles))})."
                )

            embedder = _build_cli_embedder(
                settings,
                EmbeddingCacheRepository(pools.api),
                use_fake=fake_embedder,
            )
            searcher = HybridSearcher(pools.api, embedder)
            scope = TenantScope(workspace_id=workspace.id, role=role)
            filters = SearchFilters(category=category, document_slug=document)

            info = await searcher.explain(scope, query, filters=filters, top_k=top_k)

            if explain:
                typer.echo(f"Workspace: {workspace.slug} | Rol: {role}")
                typer.echo(f"Query:     {info.query}")
                typer.echo(f"tsquery:   {info.tsquery or '(vacía)'}")
                codes_label = (
                    ", ".join(info.extracted_codes) if info.extracted_codes else "(ninguno)"
                )
                typer.echo(f"Códigos:   {codes_label}")
                typer.echo("Rankings por canal (top 10 chunk_ids):")
                for ch_name in ("semantic", "lexical", "code"):
                    ch_ids = info.channel_rankings.get(ch_name, [])[:10]
                    typer.echo(f"  - {ch_name:8s}: {ch_ids}")
                typer.echo("-" * 72)

            if not info.results:
                typer.echo("Sin resultados visibles para este rol y consulta.")
                return

            for pos, chunk in enumerate(info.results, start=1):
                page_info = (
                    f"pág. {chunk.page_start}" if chunk.page_start is not None else "sin pág."
                )
                ranks_info = ", ".join(f"{k}=#{v}" for k, v in sorted(chunk.ranks.items()))
                snippet = " ".join(chunk.content.split())
                if len(snippet) > 180:
                    snippet = snippet[:179] + "…"
                typer.echo(
                    f"[{pos}] chunk_id={chunk.chunk_id} | score={chunk.score:.5f} ({ranks_info})"
                )
                typer.echo(
                    f"    doc={chunk.document_slug} ({chunk.category}) | "
                    f"sección='{chunk.section_title}' | {page_info}"
                )
                typer.echo(f"    {snippet}")
        finally:
            await pools.close()

    try:
        asyncio.run(_run())
    except CopilotoError as exc:
        typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc


@app.command()
def seed(
    reset: Annotated[
        bool,
        typer.Option("--reset", help="Borrar y recrear los workspaces demo."),
    ] = False,
    workspace: Annotated[
        str | None,
        typer.Option("--workspace", help="Cargar únicamente el workspace con este slug."),
    ] = None,
    fake_embedder: Annotated[
        bool,
        typer.Option(
            "--fake-embedder",
            help="Usar FakeEmbedder determinista sin llamar a Gemini.",
        ),
    ] = False,
) -> None:
    """Carga los workspaces demo de seeds/ usando el pipeline real de ingesta."""
    settings = Settings()

    async def _run() -> None:
        seeds = load_seed_workspaces(SEEDS_DIR, only=workspace)
        pools = DatabasePools.from_settings(settings)
        await pools.open()
        try:
            embedder = _build_cli_embedder(
                settings,
                EmbeddingCacheRepository(pools.worker),
                use_fake=fake_embedder,
            )
            service = SeedService(
                pools,
                embedder,
                owner_dsn=settings.dsn("owner"),
                uploads_dir=settings.resolved_uploads_dir,
                max_upload_mb=settings.max_upload_mb,
            )
            results = await service.seed(seeds, reset=reset)
        finally:
            await pools.close()

        for item in results:
            if item.skipped:
                typer.echo(f"{item.slug}: ya existe, sin cambios (usá --reset para recrearlo).")
            else:
                typer.echo(f"{item.slug}: {item.documents} documentos ready, {item.chunks} chunks.")
        typer.echo(
            f"Total: {sum(r.documents for r in results)} documentos, "
            f"{sum(r.chunks for r in results)} chunks."
        )

    try:
        asyncio.run(_run())
    except CopilotoError as exc:
        typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc


@app.command("eval-retrieval")
def eval_retrieval(
    top_k: Annotated[
        int,
        typer.Option("--top-k", min=1, max=20, help="Cantidad de fragmentos por búsqueda."),
    ] = 6,
    fake_embedder: Annotated[
        bool,
        typer.Option(
            "--fake-embedder",
            help="Usar FakeEmbedder (requiere haber cargado los seeds con la misma opción).",
        ),
    ] = False,
) -> None:
    """Compara vectorial, léxico, códigos e híbrido en Hit Rate y Recall (sin modelo de chat)."""
    settings = Settings()

    async def _run() -> None:
        cases = load_cases(EVAL_CASES_DIR)
        pools = DatabasePools.from_settings(settings)
        await pools.open()
        try:
            embedder = _build_cli_embedder(
                settings,
                EmbeddingCacheRepository(pools.api),
                use_fake=fake_embedder,
            )
            results = await evaluate_retrieval(pools.api, embedder, cases, top_k=top_k)
        finally:
            await pools.close()

        now = datetime.now().astimezone()
        report = render_report(
            results, top_k=top_k, embedding_model=embedder.model_id, generated_at=now
        )
        EVAL_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        path = EVAL_REPORTS_DIR / f"retrieval-{now:%Y-%m-%d}.md"
        path.write_text(report, encoding="utf-8")
        typer.echo(report)
        typer.echo(f"Reporte guardado en {path}")

    try:
        asyncio.run(_run())
    except CopilotoError as exc:
        typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
