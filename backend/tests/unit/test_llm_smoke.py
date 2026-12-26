"""Smoke tests en vivo contra Gemini (`make test-llm`): consumen cuota y requieren API key."""

from __future__ import annotations

import math
from typing import Literal

import pytest
from google.genai import types

from copiloto.llm.gemini import build_llm
from copiloto.retrieval.embeddings import GeminiEmbedder
from copiloto.settings import Settings

pytestmark = pytest.mark.llm


@pytest.fixture
def live_settings() -> Settings:
    settings = Settings()
    if not settings.has_api_key:
        pytest.skip("Falta GEMINI_API_KEY")
    return settings


@pytest.mark.parametrize("purpose", ["chat", "eval"])
async def test_trivial_tool_returns_function_call(
    live_settings: Settings, purpose: Literal["chat", "eval"]
) -> None:
    get_weather = types.FunctionDeclaration(
        name="get_weather",
        description="Devuelve el clima actual de una ciudad.",
        parameters_json_schema={
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    )

    response = await build_llm(live_settings, purpose).generate(
        system_instruction="Usá las herramientas disponibles para responder.",
        contents=[
            types.Content(
                role="user", parts=[types.Part.from_text(text="¿Qué clima hay en Rosario?")]
            )
        ],
        tools=[get_weather],
    )

    assert [c.name for c in response.function_calls] == ["get_weather"]
    assert "rosario" in str((response.function_calls[0].args or {}).get("city", "")).lower()
    assert response.usage.prompt > 0
    assert response.usage.output > 0


async def test_embedding_has_768_dimensions_and_unit_norm(live_settings: Settings) -> None:
    assert live_settings.gemini_api_key is not None
    embedder = GeminiEmbedder(
        live_settings.gemini_api_key.get_secret_value(),
        model_id=live_settings.gemini_embed_model,
    )

    vector = await embedder.embed_query("política de devoluciones")

    assert len(vector) == 768
    assert math.sqrt(sum(v * v for v in vector)) == pytest.approx(1.0, abs=1e-6)
