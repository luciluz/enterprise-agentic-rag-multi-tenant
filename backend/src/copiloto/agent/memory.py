"""Memoria conversacional: últimas interacciones como texto plano, sin trazas ni evidencia."""

from __future__ import annotations

from collections.abc import Sequence

from google.genai import types

from copiloto.agent.state import HistoryTurn

MAX_HISTORY_CHARS = 6000


def select_history(
    history: Sequence[HistoryTurn], *, max_turns: int, max_chars: int = MAX_HISTORY_CHARS
) -> list[HistoryTurn]:
    """Conserva los turnos más recientes que entran completos en ambos límites.

    El último turno siempre se conserva, recortado si hace falta: es el que da contexto a una
    repregunta.
    """
    if not history or max_turns <= 0:
        return []

    last = history[-1]
    question = last.question[: max_chars // 2]
    selected = [HistoryTurn(question, last.answer[: max_chars - len(question)])]
    used = len(question) + len(selected[0].answer)
    for turn in reversed(history[:-1]):
        used += len(turn.question) + len(turn.answer)
        if len(selected) >= max_turns or used > max_chars:
            break
        selected.append(turn)
    return selected[::-1]


def render(
    history: Sequence[HistoryTurn], *, max_turns: int, max_chars: int = MAX_HISTORY_CHARS
) -> list[types.Content]:
    """Convierte el historial recortado en turnos alternados user/model."""
    contents: list[types.Content] = []
    for turn in select_history(history, max_turns=max_turns, max_chars=max_chars):
        contents.append(
            types.Content(role="user", parts=[types.Part.from_text(text=turn.question)])
        )
        contents.append(types.Content(role="model", parts=[types.Part.from_text(text=turn.answer)]))
    return contents
