"""Fábrica de la aplicación FastAPI y ciclo de vida de los recursos compartidos."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from copiloto import __version__
from copiloto.api.routers.health import router as health_router
from copiloto.db.pool import DatabasePools
from copiloto.logging import configure_logging
from copiloto.settings import Settings


def create_app(
    settings: Settings | None = None,
    *,
    init_pools: bool = True,
    test_db: bool = False,
) -> FastAPI:
    """Crea y configura la aplicación FastAPI de Copiloto Interno."""
    resolved_settings = settings or Settings()
    configure_logging(resolved_settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if init_pools:
            pools = DatabasePools.from_settings(resolved_settings, test=test_db)
            await pools.open()
            app.state.pools = pools
            try:
                yield
            finally:
                await pools.close()
        else:
            yield

    app = FastAPI(
        title="Copiloto Interno API",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health_router, prefix="/api")
    return app
