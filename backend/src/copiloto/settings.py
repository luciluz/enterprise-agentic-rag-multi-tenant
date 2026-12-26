"""Configuración centralizada de la aplicación basada en variables de entorno."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote_plus

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = BACKEND_ROOT / "migrations"
SEEDS_DIR = REPO_ROOT / "seeds"
EVAL_CASES_DIR = REPO_ROOT / "evals" / "cases"
EVAL_REPORTS_DIR = REPO_ROOT / "evals" / "reports"

DbRole = Literal["owner", "api", "worker"]


class AgentSettings(BaseModel):
    """Parámetros operativos y presupuestos del loop agéntico."""

    max_steps: int = 8
    max_calls_per_step: int = 4
    turn_timeout_s: int = 90
    history_turns: int = 6


class Settings(BaseSettings):
    """Configuración general del backend y construcción de DSNs de PostgreSQL."""

    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
    )

    # Gemini
    gemini_api_key: SecretStr | None = None
    gemini_chat_model: str = "gemini-3.5-flash-lite"
    gemini_eval_model: str = "gemini-3.5-flash-lite"
    gemini_embed_model: str = "gemini-embedding-001"
    gemini_thinking_budget: int = 512
    gemini_temperature: float = 0.2
    llm_rpm: int = 12
    embed_rpm: int = 60
    embed_batch_size: int = 100

    # PostgreSQL
    postgres_host: str = "localhost"
    postgres_port: int = 5434
    postgres_db: str = "copiloto"
    postgres_test_db: str = "copiloto_test"
    postgres_user: str = "postgres"
    postgres_password: SecretStr = SecretStr("cambiame_admin")
    app_owner_password: SecretStr = SecretStr("cambiame_owner")
    app_api_password: SecretStr = SecretStr("cambiame_api")
    app_worker_password: SecretStr = SecretStr("cambiame_worker")

    # Agente (soporta tanto AGENT__MAX_STEPS como las variables planas AGENT_MAX_STEPS de .env)
    agent: AgentSettings = AgentSettings()
    agent_max_steps: int | None = Field(default=None, exclude=True, repr=False)
    agent_max_calls_per_step: int | None = Field(default=None, exclude=True, repr=False)
    agent_turn_timeout_s: int | None = Field(default=None, exclude=True, repr=False)
    agent_history_turns: int | None = Field(default=None, exclude=True, repr=False)

    # Aplicación
    uploads_dir: Path = Path("./data/uploads")
    max_upload_mb: int = 20
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    log_level: str = "INFO"

    @model_validator(mode="before")
    @classmethod
    def _map_flat_agent_env(cls, data: Any) -> Any:
        """Permite configurar el agente tanto con AGENT_MAX_STEPS como con AGENT__MAX_STEPS."""
        if not isinstance(data, dict):
            return data

        flat_mapping = {
            "agent_max_steps": "max_steps",
            "AGENT_MAX_STEPS": "max_steps",
            "agent_max_calls_per_step": "max_calls_per_step",
            "AGENT_MAX_CALLS_PER_STEP": "max_calls_per_step",
            "agent_turn_timeout_s": "turn_timeout_s",
            "AGENT_TURN_TIMEOUT_S": "turn_timeout_s",
            "agent_history_turns": "history_turns",
            "AGENT_HISTORY_TURNS": "history_turns",
        }

        extracted: dict[str, Any] = {}
        for env_key, field_name in flat_mapping.items():
            if env_key in data and data[env_key] is not None:
                extracted[field_name] = data[env_key]

        if not extracted:
            return data

        merged = dict(data)
        current_agent = merged.get("agent")
        if current_agent is None:
            merged["agent"] = extracted
        elif isinstance(current_agent, dict):
            merged["agent"] = {**extracted, **current_agent}
        return merged

    @field_validator("gemini_api_key", mode="before")
    @classmethod
    def _empty_api_key_to_none(cls, value: Any) -> Any:
        """Normaliza cadenas vacías en GEMINI_API_KEY a None."""
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, SecretStr) and not value.get_secret_value().strip():
            return None
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: Any) -> list[str]:
        """Acepta orígenes CORS como lista JSON o separados por comas."""
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            return [origin.strip() for origin in stripped.split(",") if origin.strip()]
        raise ValueError("Formato inválido para cors_origins")

    @property
    def has_api_key(self) -> bool:
        """Indica si hay una clave de API de Gemini configurada."""
        return bool(self.gemini_api_key and self.gemini_api_key.get_secret_value().strip())

    @property
    def resolved_uploads_dir(self) -> Path:
        """Devuelve el directorio de uploads resuelto respecto de la raíz del repositorio."""
        if self.uploads_dir.is_absolute():
            return self.uploads_dir
        return REPO_ROOT / self.uploads_dir

    def dsn(self, role: DbRole, *, test: bool = False) -> str:
        """Construye la URI de conexión PostgreSQL para el rol indicado."""
        credentials: dict[DbRole, tuple[str, SecretStr]] = {
            "owner": ("app_owner", self.app_owner_password),
            "api": ("app_api", self.app_api_password),
            "worker": ("app_worker", self.app_worker_password),
        }
        user, secret = credentials[role]
        db_name = self.postgres_test_db if test else self.postgres_db
        return self._format_dsn(user=user, password=secret.get_secret_value(), db_name=db_name)

    def superuser_dsn(self, *, test: bool = False) -> str:
        """Construye la URI de superusuario (exclusivo para fixtures de tests de integración)."""
        db_name = self.postgres_test_db if test else self.postgres_db
        return self._format_dsn(
            user=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            db_name=db_name,
        )

    def _format_dsn(self, *, user: str, password: str, db_name: str) -> str:
        encoded_user = quote_plus(user)
        encoded_pw = quote_plus(password)
        encoded_db = quote_plus(db_name)
        return (
            f"postgresql://{encoded_user}:{encoded_pw}"
            f"@{self.postgres_host}:{self.postgres_port}/{encoded_db}"
        )
