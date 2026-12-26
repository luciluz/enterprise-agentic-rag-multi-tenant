"""Tests offline del request que arma GeminiClient y del mapeo de su respuesta."""

from __future__ import annotations

from typing import Any

import pytest
from google.genai import types
from pydantic import SecretStr

from copiloto.llm.errors import LLMRequestError, LLMUnavailable
from copiloto.llm.gemini import GeminiClient, build_llm, map_response, map_usage
from copiloto.llm.protocol import LLMClient, TokenUsage, ToolMode
from copiloto.llm.retry import RetryingLLMClient
from copiloto.settings import Settings


def _response(content: types.Content | None) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=content, finish_reason=types.FinishReason.STOP)],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=11, candidates_token_count=7, thoughts_token_count=3
        ),
    )


def test_map_usage_treats_missing_counts_as_zero() -> None:
    assert map_usage(None) == TokenUsage()
    partial = types.GenerateContentResponseUsageMetadata(prompt_token_count=5)
    assert map_usage(partial) == TokenUsage(prompt=5)


def test_map_response_preserves_content_and_skips_thoughts() -> None:
    content = types.Content(
        role="model",
        parts=[
            types.Part(text="pensando", thought=True),
            types.Part(text="hola"),
            types.Part(
                function_call=types.FunctionCall(name="ping", args={}), thought_signature=b"firma"
            ),
        ],
    )
    resp = _response(content)
    assert resp.candidates is not None

    mapped = map_response(resp, model="m", latency_ms=5)

    assert mapped.content is resp.candidates[0].content
    assert mapped.text == "hola"
    assert [c.name for c in mapped.function_calls] == ["ping"]
    assert mapped.usage == TokenUsage(prompt=11, output=7, thoughts=3)
    assert mapped.finish_reason == "STOP"


def test_map_response_without_content_or_candidates() -> None:
    empty = map_response(_response(None), model="m", latency_ms=0)
    assert empty.content.parts == []
    assert empty.function_calls == []
    assert empty.text is None

    with pytest.raises(LLMUnavailable):
        map_response(types.GenerateContentResponse(), model="m", latency_ms=0)

    blocked = types.GenerateContentResponse(
        prompt_feedback=types.GenerateContentResponsePromptFeedback(
            block_reason=types.BlockedReason.SAFETY
        )
    )
    with pytest.raises(LLMRequestError, match="SAFETY"):
        map_response(blocked, model="m", latency_ms=0)


async def test_generate_builds_expected_request(monkeypatch: pytest.MonkeyPatch) -> None:
    client = GeminiClient("modelo-x", "clave-falsa", thinking_budget=512, temperature=0.2)
    captured: dict[str, Any] = {}

    async def fake_generate(**kwargs: Any) -> types.GenerateContentResponse:
        captured.update(kwargs)
        return _response(types.Content(role="model", parts=[types.Part(text="ok")]))

    monkeypatch.setattr(client._client.aio.models, "generate_content", fake_generate)

    await client.generate(
        system_instruction="sistema",
        contents=[types.Content(role="user", parts=[types.Part(text="hola")])],
        tools=[types.FunctionDeclaration(name="ping")],
        mode=ToolMode.ANY,
        allowed_function_names=["ping"],
    )

    config: types.GenerateContentConfig = captured["config"]
    assert captured["model"] == "modelo-x"
    assert config.automatic_function_calling is not None
    assert config.automatic_function_calling.disable is True
    assert isinstance(config.tool_config, types.ToolConfig)
    calling = config.tool_config.function_calling_config
    assert calling is not None
    assert calling.mode == types.FunctionCallingConfigMode.ANY
    assert calling.allowed_function_names == ["ping"]


def test_build_llm_selects_model_and_requires_key() -> None:
    settings = Settings(_env_file=None, gemini_api_key=SecretStr("clave-falsa"))
    for purpose, model in (("chat", settings.gemini_chat_model), ("eval", "gemini-3.5-flash-lite")):
        llm = build_llm(settings, purpose)  # type: ignore[arg-type]
        assert isinstance(llm, RetryingLLMClient)
        assert isinstance(llm, LLMClient)
        assert isinstance(llm._inner, GeminiClient)
        assert llm._inner._model == model

    with pytest.raises(LLMRequestError, match="GEMINI_API_KEY"):
        build_llm(settings.model_copy(update={"gemini_api_key": None}), "chat")
