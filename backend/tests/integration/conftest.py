"""Fixtures de integración sobre la base dedicada copiloto_test."""

from __future__ import annotations

from collections.abc import AsyncIterator

import psycopg
import pytest

from copiloto.db.migrate import apply_migrations
from copiloto.db.pool import AsyncPool, DatabasePools
from copiloto.settings import MIGRATIONS_DIR, Settings


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    """Carga la configuración apuntando al entorno local."""
    return Settings()


@pytest.fixture(scope="session", autouse=True)
async def migrated_test_db(test_settings: Settings) -> None:
    """Recrea public en copiloto_test como superusuario y aplica migraciones como app_owner."""
    async with await psycopg.AsyncConnection.connect(
        test_settings.superuser_dsn(test=True),
        autocommit=True,
    ) as super_conn:
        await super_conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        await super_conn.execute("CREATE SCHEMA public")
        await super_conn.execute("ALTER SCHEMA public OWNER TO app_owner")
        await super_conn.execute("GRANT USAGE ON SCHEMA public TO app_owner, app_api, app_worker")
        await super_conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        await super_conn.execute("CREATE EXTENSION IF NOT EXISTS unaccent")

    applied = await apply_migrations(test_settings.dsn("owner", test=True), MIGRATIONS_DIR)
    assert applied == ["001", "002", "003", "004"]


@pytest.fixture(scope="session")
async def db_pools(test_settings: Settings, migrated_test_db: None) -> AsyncIterator[DatabasePools]:
    """Provee los pools reales app_api y app_worker conectados a copiloto_test."""
    pools = DatabasePools.from_settings(test_settings, test=True)
    await pools.open()
    try:
        yield pools
    finally:
        await pools.close()


@pytest.fixture
def api_pool(db_pools: DatabasePools) -> AsyncPool:
    """Pool con el rol app_api."""
    return db_pools.api


@pytest.fixture
def worker_pool(db_pools: DatabasePools) -> AsyncPool:
    """Pool con el rol app_worker."""
    return db_pools.worker


@pytest.fixture(autouse=True)
async def clean_tables(test_settings: Settings, migrated_test_db: None) -> None:
    """Limpia todas las tablas de datos entre tests manteniendo el esquema y las migraciones."""
    async with await psycopg.AsyncConnection.connect(
        test_settings.dsn("owner", test=True),
        autocommit=True,
    ) as owner_conn:
        await owner_conn.execute(
            """
            TRUNCATE
              workspaces,
              workspace_roles,
              documents,
              chunks,
              ingestion_jobs,
              embedding_cache,
              conversations,
              messages
            RESTART IDENTITY CASCADE
            """
        )
