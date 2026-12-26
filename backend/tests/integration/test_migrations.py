"""Tests de integración para el runner de migraciones SQL y el endpoint /api/health."""

from __future__ import annotations

import shutil
from pathlib import Path

import psycopg
import pytest
from httpx import ASGITransport, AsyncClient

from copiloto.api.app import create_app
from copiloto.db.migrate import apply_migrations, list_applied_migrations
from copiloto.db.pool import AsyncPool
from copiloto.domain.errors import MigrationChecksumError
from copiloto.settings import MIGRATIONS_DIR, Settings

pytestmark = pytest.mark.integration


async def test_migrations_idempotency(test_settings: Settings, api_pool: AsyncPool) -> None:
    """Ejecutar apply_migrations por segunda vez no reaplica nada ni lanza error."""
    second_run = await apply_migrations(test_settings.dsn("owner", test=True), MIGRATIONS_DIR)
    assert second_run == []

    async with api_pool.connection() as conn:
        versions = await list_applied_migrations(conn)
    assert versions == ["001", "002", "003", "004"]


async def test_migration_checksum_mismatch_raises(
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    """Si se altera una migración ya aplicada, el runner aborta con MigrationChecksumError."""
    tampered_dir = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS_DIR, tampered_dir)

    target = tampered_dir / "002_core.sql"
    target.write_text(
        target.read_text(encoding="utf-8") + "\n-- modificación prohibida\n",
        encoding="utf-8",
    )

    with pytest.raises(MigrationChecksumError, match="002"):
        await apply_migrations(test_settings.dsn("owner", test=True), tampered_dir)


async def test_migration_runs_one_transaction_per_file(
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    """Si un archivo posterior falla, las migraciones previas quedan confirmadas."""
    staged_dir = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS_DIR, staged_dir)

    (staged_dir / "005_temp_probe.sql").write_text(
        "CREATE TABLE _migration_tx_probe (id int PRIMARY KEY);\n",
        encoding="utf-8",
    )
    (staged_dir / "006_broken.sql").write_text(
        "CREATE TABLE _migration_broken (id int);\nSELECT * FROM tabla_inexistente_xyz;\n",
        encoding="utf-8",
    )

    owner_dsn = test_settings.dsn("owner", test=True)
    try:
        with pytest.raises(psycopg.errors.UndefinedTable):
            await apply_migrations(owner_dsn, staged_dir)

        async with await psycopg.AsyncConnection.connect(owner_dsn) as conn:
            versions = await list_applied_migrations(conn)
            assert versions == ["001", "002", "003", "004", "005"]
            async with conn.cursor() as cur:
                await cur.execute("SELECT to_regclass('public._migration_tx_probe') IS NOT NULL")
                assert await cur.fetchone() == (True,)
                await cur.execute("SELECT to_regclass('public._migration_broken') IS NULL")
                assert await cur.fetchone() == (True,)
    finally:
        async with await psycopg.AsyncConnection.connect(owner_dsn, autocommit=True) as conn:
            await conn.execute("DROP TABLE IF EXISTS _migration_tx_probe")
            await conn.execute("DELETE FROM schema_migrations WHERE version = '005'")


async def test_health_endpoint_with_real_database(test_settings: Settings) -> None:
    """Verifica que /api/health consulte PostgreSQL real usando el pool de app_api."""
    app = create_app(test_settings, test_db=True)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        response = await client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["db"] == "ok"
    assert payload["migrations"] == ["001", "002", "003", "004"]
