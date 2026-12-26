"""Funciones puras del servicio de chat y campos de contexto de los logs."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from copiloto.agent.state import HistoryTurn
from copiloto.domain.models import MessageRecord
from copiloto.logging import JsonLogFormatter
from copiloto.services.chat import make_title, pair_history


@pytest.mark.parametrize(
    ("question", "title"),
    [
        ("¿Cuál es  la hora\nde corte?", "¿Cuál es la hora de corte?"),
        ("uno dos tres cuatro cinco seis siete ocho", "uno dos tres cuatro cinco seis siete ocho"),
        ("1 2 3 4 5 6 7 8 9", "1 2 3 4 5 6 7 8…"),
        ("x" * 200, "x" * 80 + "…"),
    ],
)
def test_make_title(question: str, title: str) -> None:
    assert make_title(question) == title


def _message(author: str, content: str, status: str = "ok") -> MessageRecord:
    return MessageRecord(uuid4(), author, content, status, datetime.now(UTC))


def test_pair_history_skips_cancelled_and_failed_turns() -> None:
    messages = [
        _message("assistant", "respuesta cuya pregunta quedó fuera del límite"),
        _message("user", "p1"),
        _message("assistant", "r1"),
        _message("user", "cancelada"),
        _message("user", "p2"),
        _message("assistant", "Se agotó la cuota", "error"),
        _message("user", "p3"),
        _message("assistant", "No encontré información", "abstained"),
    ]
    assert pair_history(messages) == [
        HistoryTurn("p1", "r1"),
        HistoryTurn("p3", "No encontré información"),
    ]


def test_json_log_includes_turn_context() -> None:
    record = logging.LogRecord("copiloto", logging.INFO, __file__, 1, "Turno", (), None)
    context = {
        "run_id": "r1",
        "workspace_slug": "demo",
        "role": "vendedor",
        "status": "ok",
        "latency_ms": 12,
        "tokens": {"prompt": 1, "output": 2, "thoughts": 3},
    }
    record.__dict__.update(context)
    payload = json.loads(JsonLogFormatter().format(record))
    assert payload.items() >= context.items()
