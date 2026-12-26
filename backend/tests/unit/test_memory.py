"""Tests del recorte del historial conversacional."""

from __future__ import annotations

from copiloto.agent.memory import render, select_history
from copiloto.agent.state import HistoryTurn

HISTORY = [HistoryTurn(f"p{i}", f"r{i}") for i in range(10)]


def test_keeps_only_the_latest_turns_in_order() -> None:
    assert select_history(HISTORY, max_turns=3) == HISTORY[-3:]
    assert select_history(HISTORY, max_turns=0) == []
    assert select_history([], max_turns=3) == []


def test_drops_oldest_turns_over_the_character_budget() -> None:
    history = [HistoryTurn("p", "x" * 399) for _ in range(5)]
    assert select_history(history, max_turns=5, max_chars=1000) == history[-2:]


def test_last_turn_is_truncated_instead_of_dropped() -> None:
    [turn] = select_history([HistoryTurn("p" * 10, "x" * 500)], max_turns=2, max_chars=100)
    assert turn == HistoryTurn("p" * 10, "x" * 90)


def test_renders_plain_text_without_tool_traces() -> None:
    contents = render([HistoryTurn("¿Corte?", "11:00 [1]")], max_turns=6)

    assert [(c.role, [p.text for p in c.parts or []]) for c in contents] == [
        ("user", ["¿Corte?"]),
        ("model", ["11:00 [1]"]),
    ]
    assert not any(p.function_call or p.function_response for c in contents for p in c.parts or [])
