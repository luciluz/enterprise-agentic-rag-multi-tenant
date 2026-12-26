"""Tests unitarios offline para Settings, DSNs y endpoint /api/health simulado."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from copiloto.api.app import create_app
from copiloto.api.deps import get_api_pool
from copiloto.settings import Settings

_ENV_KEYS_TO_CLEAR = (
    "GEMINI_API_KEY",
    "GEMINI_CHAT_MODEL",
    "GEMINI_EVAL_MODEL",
    "GEMINI_EMBED_MODEL",
    "GEMINI_THINKING_BUDGET",
    "GEMINI_TEMPERATURE",
    "LLM_RPM",
    "EMBED_RPM",
    "EMBED_BATCH_SIZE",
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "POSTGRES_DB",
    "POSTGRES_TEST_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "APP_OWNER_PASSWORD",
    "APP_API_PASSWORD",
    "APP_WORKER_PASSWORD",
    "AGENT_MAX_STEPS",
    "AGENT_MAX_CALLS_PER_STEP",
    "AGENT_TURN_TIMEOUT_S",
    "AGENT_HISTORY_TURNS",
    "AGENT__MAX_STEPS",
    "UPLOADS_DIR",
    "MAX_UPLOAD_MB",
    "CORS_ORIGINS",
    "LOG_LEVEL",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Aísla los tests unitarios de cualquier variable de entorno del sistema."""
    for key in _ENV_KEYS_TO_CLEAR:
        monkeypatch.delenv(key, raising=False)


def test_default_settings() -> None:
    """Verifica que los valores por defecto coincidan con las decisiones cerradas (§C y §3.3)."""
    settings = Settings(_env_file=None)

    assert settings.gemini_api_key is None
    assert settings.has_api_key is False
    assert settings.gemini_chat_model == "gemini-3.5-flash-lite"
    assert settings.llm_rpm == 12
    assert settings.gemini_eval_model == "gemini-3.5-flash-lite"
    assert settings.gemini_embed_model == "gemini-embedding-001"
    assert settings.gemini_thinking_budget == 512
    assert settings.gemini_temperature == 0.2
    assert settings.postgres_host == "localhost"
    assert settings.postgres_port == 5434
    assert settings.postgres_db == "copiloto"
    assert settings.postgres_test_db == "copiloto_test"
    assert settings.agent.max_steps == 8
    assert settings.agent.max_calls_per_step == 4
    assert settings.agent.turn_timeout_s == 90
    assert settings.agent.history_turns == 6
    assert settings.cors_origins == ["http://localhost:5173"]


def test_dsn_construction_and_escaping() -> None:
    """Verifica la construcción de las tres DSN para producción y test, escapando caracteres."""
    settings = Settings(
        _env_file=None,
        postgres_host="db.internal",
        postgres_port=5434,
        postgres_db="copiloto_prod",
        postgres_test_db="copiloto_testing",
        app_owner_password=SecretStr("own@r:1/2"),
        app_api_password=SecretStr("api_secret"),
        app_worker_password=SecretStr("wrk#pass"),
    )

    assert (
        settings.dsn("owner")
        == "postgresql://app_owner:own%40r%3A1%2F2@db.internal:5434/copiloto_prod"
    )
    assert settings.dsn("api") == "postgresql://app_api:api_secret@db.internal:5434/copiloto_prod"
    assert (
        settings.dsn("worker", test=True)
        == "postgresql://app_worker:wrk%23pass@db.internal:5434/copiloto_testing"
    )


def test_env_parsing_flat_agent_cors_and_empty_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifica compatibilidad con AGENT_MAX_STEPS plano, CORS separado por comas y key vacía."""
    monkeypatch.setenv("GEMINI_API_KEY", "   ")
    monkeypatch.setenv("AGENT_MAX_STEPS", "12")
    monkeypatch.setenv("AGENT_HISTORY_TURNS", "4")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173, http://127.0.0.1:5173")

    settings = Settings(_env_file=None)
    assert settings.gemini_api_key is None
    assert settings.has_api_key is False
    assert settings.agent.max_steps == 12
    assert settings.agent.history_turns == 4
    assert settings.cors_origins == ["http://localhost:5173", "http://127.0.0.1:5173"]

    monkeypatch.setenv("GEMINI_API_KEY", "AIza-fake-test-key")
    settings_with_key = Settings(_env_file=None)
    assert settings_with_key.has_api_key is True


async def test_health_endpoint_offline_override() -> None:
    """Verifica el contrato de /api/health sin requerir PostgreSQL real."""

    class _FakeCursor:
        def __init__(self) -> None:
            self._step = 0

        async def __aenter__(self) -> _FakeCursor:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def execute(self, query: str) -> None:
            self._step += 1

        async def fetchone(self) -> tuple[bool]:
            return (True,)

        async def fetchall(self) -> list[tuple[str]]:
            return [("001",), ("002",), ("003",), ("004",)]

    class _FakeConn:
        async def execute(self, query: str) -> None:
            return None

        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

    class _FakePool:
        @asynccontextmanager
        async def connection(self) -> AsyncIterator[_FakeConn]:
            yield _FakeConn()

    settings = Settings(_env_file=None)
    app = create_app(settings, init_pools=False)
    fake_pool: Any = _FakePool()
    app.dependency_overrides[get_api_pool] = lambda: fake_pool

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["migrations"] == ["001", "002", "003", "004"]
    assert body["models"] == {
        "chat": "gemini-3.5-flash-lite",
        "eval": "gemini-3.5-flash-lite",
        "embed": "gemini-embedding-001",
    }
    assert body["has_api_key"] is False
