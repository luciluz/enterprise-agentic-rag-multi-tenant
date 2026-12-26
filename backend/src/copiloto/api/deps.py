"""Dependencias compartidas de FastAPI (configuración y pools de base de datos)."""

from __future__ import annotations

from fastapi import Request

from copiloto.db.pool import AsyncPool, DatabasePools
from copiloto.settings import Settings


def get_settings(request: Request) -> Settings:
    """Obtiene la instancia de Settings almacenada en el estado de la aplicación."""
    settings: Settings = request.app.state.settings
    return settings


def get_pools(request: Request) -> DatabasePools:
    """Obtiene los pools de conexiones del estado de la aplicación."""
    pools: DatabasePools = request.app.state.pools
    return pools


def get_api_pool(request: Request) -> AsyncPool:
    """Obtiene el pool con privilegios app_api."""
    return get_pools(request).api


def get_worker_pool(request: Request) -> AsyncPool:
    """Obtiene el pool con privilegios app_worker."""
    return get_pools(request).worker
