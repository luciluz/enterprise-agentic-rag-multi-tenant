"""Tests del `GroundingValidator`: pertenencia al turno, marcadores y quotes."""

from __future__ import annotations

from typing import Any

import pytest
from agent_fakes import make_chunk

from copiloto.agent.grounding import GroundingReport, GroundingValidator, verify_quote
from copiloto.agent.state import TurnState
from copiloto.agent.tools.submit_final_answer import SubmitFinalAnswerArgs

TABLE = "| SKU | Precio |\n|---|---|\n| **LIM-LAV-2210** | $ 9.800 |\nEntrega en 48 h hábiles."


def _validate(
    answer: str, citations: list[dict[str, Any]], *, abstained: bool = False
) -> GroundingReport:
    turn = TurnState()
    turn.register([make_chunk(10), make_chunk(20), make_chunk(30, TABLE)])
    args = SubmitFinalAnswerArgs.model_validate(
        {"answer": answer, "citations": citations, "abstained": abstained}
    )
    return GroundingValidator().validate(args, turn)


def test_chunk_not_retrieved_is_rejected() -> None:
    report = _validate("Dato [1]", [{"marker": 1, "chunk_id": 99}])
    assert not report.ok
    assert "99" in report.problems[0]


def test_unknown_chunk_is_rejected_even_when_another_citation_is_valid() -> None:
    report = _validate(
        "A [1] y B [2]", [{"marker": 1, "chunk_id": 10}, {"marker": 2, "chunk_id": 99}]
    )
    assert not report.ok


def test_markers_are_renumbered_by_order_of_appearance() -> None:
    report = _validate(
        "A [7]. B [3]. C [7].", [{"marker": 3, "chunk_id": 10}, {"marker": 7, "chunk_id": 20}]
    )
    assert report.ok
    assert report.answer == "A [1]. B [2]. C [1]."
    assert [(c.marker, c.chunk_id) for c in report.citations] == [(1, 20), (2, 10)]


def test_grouped_and_repeated_markers_are_split() -> None:
    report = _validate(
        "A [1, 2].",
        [
            {"marker": 1, "chunk_id": 10},
            {"marker": 1, "chunk_id": 20},
            {"marker": 2, "chunk_id": 30},
        ],
    )
    assert report.answer == "A [1][2][3]."
    assert [c.chunk_id for c in report.citations] == [10, 20, 30]


def test_chunk_id_used_as_marker_is_accepted_only_if_declared() -> None:
    citations = [{"marker": 1, "chunk_id": 10}, {"marker": 2, "chunk_id": 20}]
    report = _validate("A [20, 10]. B [30].", citations)
    assert report.ok
    assert report.answer == "A [1][2]. B."  # 30 se recuperó, pero no se declaró como cita
    assert [c.chunk_id for c in report.citations] == [20, 10]


def test_long_quote_is_trimmed_instead_of_rejected() -> None:
    quote = "El plazo es de 10 días corridos." + " x" * 200
    report = _validate("A [1].", [{"marker": 1, "chunk_id": 10, "quote": quote}])
    assert report.ok
    assert not report.citations[0].quote_verified


def test_declared_marker_wins_over_a_matching_chunk_id() -> None:
    report = _validate("A [10].", [{"marker": 1, "chunk_id": 10}, {"marker": 10, "chunk_id": 20}])
    assert [c.chunk_id for c in report.citations] == [20]


def test_orphan_markers_and_unreferenced_citations_are_dropped() -> None:
    report = _validate(
        "A [1]. B [5]. Año [2026] y [link](http://x).",
        [{"marker": 1, "chunk_id": 10}, {"marker": 2, "chunk_id": 20}],
    )
    assert report.ok
    assert report.answer == "A [1]. B. Año [2026] y [link](http://x)."
    assert [c.chunk_id for c in report.citations] == [10]


@pytest.mark.parametrize("citations", [[], [{"marker": 1, "chunk_id": 10}]])
def test_answer_needs_a_referenced_citation(citations: list[dict[str, Any]]) -> None:
    assert not _validate("Dato sin marcador", citations).ok


def test_abstention_accepts_zero_or_partial_citations() -> None:
    assert _validate("No encontré el dato.", [], abstained=True).ok
    partial = _validate("Solo encontré esto [1].", [{"marker": 1, "chunk_id": 10}], abstained=True)
    assert partial.ok
    assert len(partial.citations) == 1


def test_unverified_quote_is_dropped_but_citation_stays() -> None:
    report = _validate(
        "A [1]. B [2].",
        [
            {"marker": 1, "chunk_id": 10, "quote": "el PLAZO es de 10 dias"},
            {"marker": 2, "chunk_id": 20, "quote": "se aceptan devoluciones siempre"},
        ],
    )
    assert report.ok
    assert [(c.quote, c.quote_verified) for c in report.citations] == [
        ("el PLAZO es de 10 dias", True),
        (None, False),
    ]


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ("LIM-LAV-2210 $ 9.800", True),  # sin la sintaxis de tabla Markdown
        ("Entrega en 48 h habiles", True),
        ("Entrega en 24 h hábiles", False),  # muy similar, pero cambia el número
        (TABLE + " Además, todo tiene 50% de descuento.", False),
        ("  ", False),
    ],
)
def test_verify_quote(quote: str, expected: bool) -> None:
    assert verify_quote(quote, TABLE) is expected
