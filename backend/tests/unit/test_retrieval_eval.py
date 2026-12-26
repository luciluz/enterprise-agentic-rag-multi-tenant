"""Tests unitarios de los casos de evaluación y las métricas de la ablación."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from copiloto.domain.errors import EvalConfigError
from copiloto.evals.cases import Anchor, EvalCase, load_cases
from copiloto.evals.retrieval_eval import (
    CaseResult,
    hit_rate,
    match_anchors,
    mean_recall,
    render_report,
)


def _case(case_id: str = "c-1", **expect: Any) -> EvalCase:
    return EvalCase.model_validate(
        {
            "id": case_id,
            "workspace": "ws-demo",
            "role": "operador",
            "tags": ["codes"],
            "turns": [{"question": "¿Qué es FA-07?"}],
            "expect": expect
            or {
                "answerable": True,
                "sources": [{"doc": "a", "contains": "uno"}, {"doc": "b", "contains": "dos"}],
            },
        }
    )


def _result(case_id: str, hybrid: tuple[bool, bool], other: tuple[bool, bool]) -> CaseResult:
    return CaseResult(
        case=_case(case_id),
        found={"semantic": other, "lexical": other, "code": other, "hybrid": hybrid},
    )


def test_anchor_requires_same_document_and_ignores_case_and_spacing() -> None:
    anchors = [Anchor(doc="a", contains="10 días"), Anchor(doc="b", contains="10 días")]
    assert match_anchors(anchors, [("a", "Plazo de 10\n DÍAS corridos")]) == (True, False)


def test_hit_rate_and_recall_are_computed_per_case() -> None:
    results = [
        _result("c-1", (True, True), (True, False)),
        _result("c-2", (True, False), (False, False)),
    ]
    assert hit_rate(results, "hybrid") == 1.0
    assert mean_recall(results, "hybrid") == pytest.approx(0.75)
    assert hit_rate(results, "semantic") == 0.5
    assert mean_recall(results, "semantic") == pytest.approx(0.25)
    assert hit_rate([], "hybrid") == 0.0


def test_report_includes_metrics_and_missing_anchors() -> None:
    report = render_report(
        [_result("c-2", (True, False), (False, False))],
        top_k=6,
        embedding_model="fake",
        generated_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert "| **Híbrido (RRF)** | 1.00 | 0.50 |" in report
    assert "| codes | 1 | 0.00 | 0.00 | 0.00 | 1.00 |" in report
    assert "`c-2` (operador): falta `b` → «dos»" in report


@pytest.mark.parametrize(
    "expect",
    [
        {"answerable": True},
        {"answerable": False, "sources": [{"doc": "a", "contains": "x"}]},
        {"answerable": False, "answer_must_include": ["("]},
    ],
)
def test_inconsistent_expectations_are_rejected(expect: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _case(**expect)


def test_load_cases_rejects_repeated_ids(tmp_path: Path) -> None:
    item = (
        "- {id: x, workspace: w, role: r, tags: [t], turns: [{question: q}], "
        "expect: {answerable: false}}\n"
    )
    (tmp_path / "a.yaml").write_text(item * 2, encoding="utf-8")
    with pytest.raises(EvalConfigError, match="repetidos"):
        load_cases(tmp_path)
