"""Fábrica de la aplicación FastAPI y ciclo de vida de los recursos compartidos."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from copiloto import __version__
from copiloto.agent.runner import AgentRunner, forward_retry
from copiloto.agent.tools.registry import ToolRegistry
from copiloto.api.errors import register_error_handlers
from copiloto.api.routers import chat, conversations, documents, health, workspaces
from copiloto.db.pool import DatabasePools
from copiloto.ingestion.pipeline import IngestionPipeline
from copiloto.ingestion.worker import IngestionWorker
from copiloto.llm.gemini import build_llm
from copiloto.llm.protocol import Embedder, LLMClient
from copiloto.llm.rate_limit import AsyncTokenBucket
from copiloto.logging import configure_logging
from copiloto.repositories.chunks import ChunkRepository
from copiloto.repositories.conversations import ConversationRepository
from copiloto.repositories.documents import DocumentRepository
from copiloto.repositories.embedding_cache import EmbeddingCacheRepository
from copiloto.retrieval.embeddings import build_embedder
from copiloto.retrieval.hybrid import HybridSearcher
from copiloto.services.chat import ChatService
from copiloto.settings import Settings

logger = logging.getLogger(__name__)

WORKER_SHUTDOWN_S = 10.0


def _build_chat(
    settings: Settings, pools: DatabasePools, llm: LLMClient, embedder: Embedder
) -> ChatService:
    return ChatService(
        runner=AgentRunner(llm, ToolRegistry.default(), settings.agent),
        searcher=HybridSearcher(pools.api, embedder),
        conversations=ConversationRepository(pools.api),
        chunks=ChunkRepository(pools.api),
        documents=DocumentRepository(pools.api),
        history_turns=settings.agent.history_turns,
    )


@asynccontextmanager
async def _running_worker(
    settings: Settings, pools: DatabasePools, embedder: Embedder
) -> AsyncIterator[None]:
    """Corre el worker de ingesta en segundo plano y lo detiene en orden al salir."""
    pipeline = IngestionPipeline(pools.worker, embedder, base_dir=settings.resolved_uploads_dir)
    stop = asyncio.Event()
    task = asyncio.create_task(IngestionWorker(pools.worker, pipeline).run_forever(stop))
    try:
        yield
    finally:
        stop.set()
        # Deja terminar el job en curso; si no llega, lo cancela y vuelve a la cola.
        done, _ = await asyncio.wait({task}, timeout=WORKER_SHUTDOWN_S)
        if not done:
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def create_app(
    settings: Settings | None = None,
    *,
    init_pools: bool = True,
    test_db: bool = False,
    llm: LLMClient | None = None,
    embedder: Embedder | None = None,
) -> FastAPI:
    """Crea y configura la aplicación; `llm` y `embedder` se inyectan en los tests."""
    resolved_settings = settings or Settings()
    configure_logging(resolved_settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if not init_pools:
            yield
            return

        pools = DatabasePools.from_settings(resolved_settings, test=test_db)
        await pools.open()
        app.state.pools = pools
        try:
            app_llm, app_embedder = llm, embedder
            if resolved_settings.has_api_key:
                # Un solo cliente y un solo limitador por proceso: todos los turnos comparten el
                # cupo, y `forward_retry` deriva cada reintento al turno que lo originó (§D.2).
                app_llm = app_llm or build_llm(
                    resolved_settings,
                    "chat",
                    rate_limiter=AsyncTokenBucket(resolved_settings.llm_rpm),
                    on_retry=forward_retry,
                )
                app_embedder = app_embedder or build_embedder(
                    resolved_settings, EmbeddingCacheRepository(pools.api)
                )
            if app_embedder is None:
                logger.warning("Sin GEMINI_API_KEY: el chat y la ingesta quedan deshabilitados")
                yield
                return
            if app_llm is not None:
                app.state.chat = _build_chat(resolved_settings, pools, app_llm, app_embedder)
            async with _running_worker(resolved_settings, pools, app_embedder):
                yield
        finally:
            await pools.close()

    app = FastAPI(title="Copiloto Interno API", version=__version__, lifespan=lifespan)
    app.state.settings = resolved_settings
    app.state.chat = None

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_error_handlers(app)

    for module in (health, workspaces, documents, conversations, chat):
        app.include_router(module.router, prefix="/api")
    return app
