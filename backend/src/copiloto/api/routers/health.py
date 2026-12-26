"""Endpoint de estado del servicio, conectividad de base de datos, migraciones y modelos."""

from __future__ import annotations

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from copiloto.api.deps import get_api_pool, get_settings
from copiloto.db.migrate import list_applied_migrations
from copiloto.db.pool import AsyncPool
from copiloto.settings import Settings

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


class ActiveModels(BaseModel):
    """Modelos de Gemini configurados actualmente."""

    chat: str
    eval: str
    embed: str


class HealthResponse(BaseModel):
    """Estado operativo del backend y su base de datos."""

    status: Literal["ok", "degraded"]
    db: Literal["ok", "error"]
    migrations: list[str]
    models: ActiveModels
    has_api_key: bool


@router.get("/health", response_model=HealthResponse)
async def get_health(
    settings: Annotated[Settings, Depends(get_settings)],
    pool: Annotated[AsyncPool, Depends(get_api_pool)],
) -> HealthResponse:
    """Verifica la conexión a PostgreSQL, las migraciones aplicadas y la configuración activa."""
    db_status: Literal["ok", "error"] = "ok"
    overall_status: Literal["ok", "degraded"] = "ok"
    migrations: list[str] = []

    try:
        async with pool.connection() as conn:
            await conn.execute("SELECT 1")
            migrations = await list_applied_migrations(conn)
    except Exception:
        logger.exception("Fallo al verificar la salud de PostgreSQL")
        db_status = "error"
        overall_status = "degraded"

    return HealthResponse(
        status=overall_status,
        db=db_status,
        migrations=migrations,
        models=ActiveModels(
            chat=settings.gemini_chat_model,
            eval=settings.gemini_eval_model,
            embed=settings.gemini_embed_model,
        ),
        has_api_key=settings.has_api_key,
    )
