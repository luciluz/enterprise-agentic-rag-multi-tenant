"""Runner propio de migraciones SQL numeradas con verificación de checksum SHA-256."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import psycopg
from psycopg import AsyncConnection

from copiloto.domain.errors import MigrationChecksumError, MigrationError

_INIT_MIGRATIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  version    text PRIMARY KEY,
  checksum   text NOT NULL,
  applied_at timestamptz NOT NULL DEFAULT now()
);

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_api') THEN
    GRANT SELECT ON TABLE schema_migrations TO app_api;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_worker') THEN
    GRANT SELECT ON TABLE schema_migrations TO app_worker;
  END IF;
END $$;
"""


def _discover_migrations(directory: Path) -> list[tuple[str, Path, str, str]]:
    """Descubre y valida archivos `<version>_<nombre>.sql` ordenados por versión."""
    if not directory.is_dir():
        raise MigrationError(f"El directorio de migraciones no existe: {directory}")

    discovered: list[tuple[str, Path, str, str]] = []
    seen_versions: dict[str, Path] = {}

    for sql_file in sorted(directory.glob("*.sql")):
        version = sql_file.stem.split("_", 1)[0]
        if not version:
            raise MigrationError(f"Nombre de archivo de migración inválido: {sql_file.name}")
        if version in seen_versions:
            other = seen_versions[version].name
            raise MigrationError(
                f"Versión de migración duplicada '{version}': {other} y {sql_file.name}"
            )
        seen_versions[version] = sql_file

        raw_text = sql_file.read_text(encoding="utf-8").replace("\r\n", "\n")
        checksum = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        discovered.append((version, sql_file, raw_text, checksum))

    return discovered


async def apply_migrations(dsn: str, directory: Path) -> list[str]:
    """Aplica las migraciones pendientes en transacciones individuales y retorna las aplicadas."""
    migrations = _discover_migrations(directory)
    applied_now: list[str] = []

    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
        async with conn.transaction():
            await conn.execute(_INIT_MIGRATIONS_TABLE_SQL)

        async with conn.cursor() as cur:
            await cur.execute("SELECT version, checksum FROM schema_migrations ORDER BY version")
            rows = await cur.fetchall()
        existing: dict[str, str] = {str(row[0]): str(row[1]) for row in rows}

        for version, sql_file, sql_text, checksum in migrations:
            if version in existing:
                if existing[version] != checksum:
                    raise MigrationChecksumError(
                        f"El checksum de la migración aplicada '{version}' ({sql_file.name}) "
                        f"cambió: registrado={existing[version]}, actual={checksum}"
                    )
                continue

            async with conn.transaction():
                await conn.execute(sql_text.encode("utf-8"))
                await conn.execute(
                    "INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)",
                    (version, checksum),
                )
            applied_now.append(version)

    return applied_now


async def list_applied_migrations(conn: AsyncConnection[Any]) -> list[str]:
    """Devuelve la lista ordenada de versiones aplicadas en la base de datos."""
    async with conn.cursor() as cur:
        await cur.execute("SELECT to_regclass('public.schema_migrations') IS NOT NULL")
        exists_row = await cur.fetchone()
        if not exists_row or not exists_row[0]:
            return []

        await cur.execute("SELECT version FROM schema_migrations ORDER BY version")
        rows = await cur.fetchall()
    return [str(row[0]) for row in rows]
