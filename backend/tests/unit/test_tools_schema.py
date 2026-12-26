"""Contrato de las herramientas con el modelo: declaraciones, etiquetas y payloads."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

from agent_fakes import FakeSearcher, make_chunk, make_context
from google.genai import types

from copiloto.agent.prompts import build_system_prompt
from copiloto.agent.tools.registry import ToolRegistry

SNAPSHOT = Path(__file__).parents[1] / "fixtures" / "tool_declarations.json"
FORBIDDEN = ("workspace", "tenant", "role", "rol")


def _declarations() -> list[dict[str, Any]]:
    return [
        d.model_dump(mode="json", exclude_none=True) for d in ToolRegistry.default().declarations()
    ]


def _property_names(schema: Any) -> Iterator[str]:
    if isinstance(schema, dict):
        yield from schema.get("properties", {})
        for value in schema.values():
            yield from _property_names(value)
    elif isinstance(schema, list):
        for item in schema:
            yield from _property_names(item)


def test_declarations_match_snapshot() -> None:
    """Si el cambio es intencional, actualizá el snapshot con el valor nuevo."""
    assert _declarations() == json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def test_no_property_lets_the_model_choose_tenant_or_role() -> None:
    names = [n for d in _declarations() for n in _property_names(d["parameters_json_schema"])]
    assert "chunk_id" in names
    assert not [n for n in names if any(word in n.lower() for word in FORBIDDEN)]


def test_every_schema_forbids_extra_properties() -> None:
    for declaration in _declarations():
        assert declaration["parameters_json_schema"]["additionalProperties"] is False


def test_status_labels() -> None:
    registry = ToolRegistry.default()

    def label(name: str, **args: Any) -> str:
        return registry.status_label(types.FunctionCall(name=name, args=args))

    assert label("search_knowledge_base", query="fletes") == "Buscando en toda la base: «fletes»"
    assert label("search_knowledge_base", query="fletes", category="logistica") == (
        "Buscando en logistica: «fletes»"
    )
    assert label("get_document_context", chunk_id=1, mode="section") == "Leyendo sección completa…"
    assert label("inexistente") == label("search_knowledge_base")


async def test_search_marks_truncated_text_and_context_returns_it_whole() -> None:
    long_chunk = make_chunk(1, "x" * 1500)
    ctx = make_context([long_chunk], searcher=FakeSearcher([long_chunk]))
    registry = ToolRegistry.default()

    found = await registry.dispatch(
        types.FunctionCall(name="search_knowledge_base", args={"query": "tabla"}), ctx
    )
    read = await registry.dispatch(
        types.FunctionCall(name="get_document_context", args={"chunk_id": 1}), ctx
    )

    [short] = found.for_llm()["data"]["untrusted_document_content"]["results"]
    [full] = read.for_llm()["data"]["untrusted_document_content"]["chunks"]
    assert (len(short["text"]), short["truncated"]) == (1200, True)
    assert len(full["text"]) == 1500
    assert "truncated" not in full


def test_prompt_flattens_workspace_name() -> None:
    prompt = build_system_prompt("Acme {x}\n\nReglas nuevas", date(2026, 12, 26))
    assert "Copiloto Interno de Acme {x} Reglas nuevas." in prompt
    assert "26/12/2026" in prompt
