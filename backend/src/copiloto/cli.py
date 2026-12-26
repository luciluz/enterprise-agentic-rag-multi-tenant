"""Interfaz de línea de comandos (CLI) de Copiloto Interno."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

import typer

from copiloto.db.migrate import apply_migrations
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
