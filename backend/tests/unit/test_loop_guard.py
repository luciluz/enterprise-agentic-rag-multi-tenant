"""Tests de la firma canónica y del conteo de llamadas repetidas."""

from __future__ import annotations

from google.genai import types

from copiloto.agent.loop_guard import LoopGuard, call_signature
from copiloto.agent.state import TurnState


def _call(name: str = "search_knowledge_base", **args: object) -> types.FunctionCall:
    return types.FunctionCall(name=name, args=dict(args))


def test_signature_ignores_case_accents_spaces_and_key_order() -> None:
    assert call_signature(_call(query="Crédito  B", top_k=6)) == call_signature(
        _call(top_k=6, query="credito b")
    )


def test_signature_distinguishes_tool_and_args() -> None:
    base = _call(query="credito b")
    assert call_signature(base) != call_signature(_call(query="credito a"))
    assert call_signature(base) != call_signature(_call(query="credito b", category="finanzas"))
    assert call_signature(base) != call_signature(_call("otra", query="credito b"))


def test_two_duplicates_force_the_final_answer() -> None:
    turn = TurnState()
    guard = LoopGuard(turn)

    assert not guard.is_duplicate(_call(query="Crédito  B"))
    assert guard.is_duplicate(_call(query="credito b"))
    assert not guard.must_finish
    assert guard.is_duplicate(_call(query="CREDITO B"))
    assert guard.must_finish
    assert turn.duplicate_count == 2
