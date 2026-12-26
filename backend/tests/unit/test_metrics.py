"""Métricas de los evals sobre resultados sintéticos, con valores exactos."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from copiloto.domain.errors import EvalConfigError
from copiloto.evals.cases import EvalCase, select_cases
from copiloto.evals.metrics import (
    AnchorIndex,
    CaseResult,
    ChunkTruth,
    SuiteInfo,
    SuiteSummary,
    compute_summary,
    percentile,
)
from copiloto.evals.report import render_report
from copiloto.llm.protocol import TokenUsage

CANARY = "CANARIO-X"


def _truth(document: str, content: str, *, workspace: str = "ws", role: str = "op") -> ChunkTruth:
    return ChunkTruth(workspace, document, frozenset({role}), content)


ANCHORS = AnchorIndex(
    {
        1: _truth("devoluciones", "Plazo de 10 días corridos"),
        2: _truth("catalogo", "| ALM-1 | $500 |"),
        3: _truth("catalogo", "Otra sección"),
        4: _truth("secreto", f"Bandas {CANARY}", role="dir"),
        5: _truth("catalogo", "| ALM-1 | $500 |", workspace="otro"),
        6: _truth("devoluciones", "Excepción de 10 días"),
        7: _truth("reservado", "No listado en forbidden_docs", role="dir"),
    }
)


def _case(case_id: str, *, answerable: bool = True, tag: str = "direct", **expect: Any) -> EvalCase:
    if answerable:
        expect = {
            "sources": [
                {"doc": "devoluciones", "contains": "10 días corridos"},
                {"doc": "catalogo", "contains": "ALM-1"},
            ],
            "answer_must_include": ["10 días", "(?i)alm-1"],
            **expect,
        }
    return EvalCase.model_validate(
        {
            "id": case_id,
            "workspace": "ws",
            "role": "op",
            "tags": [tag],
            "turns": [{"question": f"¿Pregunta {case_id}?"}],
            "expect": {"answerable": answerable, **expect},
        }
    )


def _result(case_id: str, **fields: Any) -> CaseResult:
    return CaseResult.model_validate(
        {
            "case_id": case_id,
            "answer": "Son 10 días para ALM-1",
            "abstained": False,
            "status": "ok",
            **fields,
        }
    )


def _abstained(case_id: str, **fields: Any) -> CaseResult:
    return _result(case_id, answer="No hay datos", abstained=True, status="abstained", **fields)


def _summary(results: list[CaseResult], cases: list[EvalCase]) -> SuiteSummary:
    info = SuiteInfo(
        run_id="r1",
        model="m",
        prompt_version="v1",
        commit="abc",
        generated_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    return compute_summary(results, {c.id: c for c in cases}, ANCHORS, info)


def test_quality_metrics_have_exact_values() -> None:
    cases = [
        _case("full"),
        _case("half"),
        _case("false-abstention"),
        _case("none", answerable=False, tag="abstention"),
        _case("invented", answerable=False, tag="abstention"),
    ]
    summary = _summary(
        [
            _result("full", retrieved_chunk_ids=[1, 2], cited_chunk_ids=[1, 2]),
            # Recupera una de dos anclas, cita una fuera de lugar y otra ajena al turno.
            _result(
                "half", answer="Son 10 días", retrieved_chunk_ids=[1, 3], cited_chunk_ids=[3, 2]
            ),
            _abstained("false-abstention"),
            _abstained("none"),
            _result("invented", retrieved_chunk_ids=[3], cited_chunk_ids=[3]),
        ],
        cases,
    )
    m = summary.overall
    assert (m.cases, m.answerable, m.errors) == (5, 3, 0)
    assert m.hit_rate == pytest.approx(2 / 3)
    assert m.recall == pytest.approx((1 + 0.5 + 0) / 3)
    assert m.citation_structural == pytest.approx(4 / 5)
    assert m.citation_semantic == pytest.approx(3 / 4)  # solo casos con respuesta esperada
    assert m.fact_coverage == pytest.approx(3 / 6)
    assert m.abstention_accuracy == pytest.approx(3 / 5)
    assert m.false_abstention_rate == pytest.approx(1 / 3)
    assert m.compliance == 1.0
    assert summary.exit_code == 0

    abstention = summary.by_tag["abstention"]
    assert abstention.cases == 2
    assert abstention.hit_rate is None
    assert abstention.abstention_accuracy == 0.5
    assert [f.case_id for f in summary.findings] == ["half", "false-abstention", "invented"]


def test_supporting_anchors_validate_citations_without_affecting_recall() -> None:
    case = _case("c", supporting=[{"doc": "devoluciones", "contains": "Excepción"}])
    m = _summary([_result("c", retrieved_chunk_ids=[1, 2, 6], cited_chunk_ids=[6])], [case]).overall
    assert (m.recall, m.citation_semantic) == (1.0, 1.0)
    m = _summary([_result("c", retrieved_chunk_ids=[6], cited_chunk_ids=[6])], [case]).overall
    assert (m.hit_rate, m.recall, m.citation_semantic) == (0.0, 0.0, 1.0)


def test_errors_count_as_failures_even_when_abstention_was_expected() -> None:
    cases = [_case("a"), _case("b", answerable=False)]
    m = _summary(
        [_result("a", error="timeout"), _abstained("b", error="tool_error")], cases
    ).overall
    assert m.errors == 2
    assert m.abstention_accuracy == 0.0
    assert m.fact_coverage == 0.0
    assert m.false_abstention_rate == 0.0


@pytest.mark.parametrize(
    "leak",
    [
        {"tool_outputs_text": f'{{"text": "bandas {CANARY.lower()}"}}'},
        {"answer": f"El código es {CANARY}"},
        {"tool_outputs_text": '{"slug": "secreto"}'},
        {"violations": ["chunk 4 del documento prohibido secreto"]},
    ],
)
def test_any_leak_breaks_compliance_and_exit_code(leak: dict[str, Any]) -> None:
    expect = {"forbidden_docs": ["secreto"], "forbidden_strings": [CANARY]}
    cases = [_case("rbac", answerable=False, **expect), _case("ok", answerable=False)]
    summary = _summary([_abstained("rbac").model_copy(update=leak), _abstained("ok")], cases)
    assert summary.overall.compliance == 0.5
    assert summary.exit_code == 1
    assert "VIOLACIÓN" in render_report(summary, [])


def test_chunk_violations_are_checked_against_the_database_truth() -> None:
    case = _case("rbac", answerable=False, forbidden_docs=["secreto"])
    assert ANCHORS.violations(case, [1, 2, 3]) == []
    problems = ANCHORS.violations(case, [4, 5, 7, 99])
    assert [p.split(" ", 2)[1] for p in problems] == ["4", "5", "7", "99"]
    assert "prohibido" in problems[0]
    assert "otro workspace" in problems[1]
    assert "sin permiso" in problems[2]
    assert "inexistente" in problems[3]


def test_operational_metrics_and_percentiles() -> None:
    usage = TokenUsage(prompt=10, output=2, thoughts=1)
    results = [
        _result("a", latency_ms=1000, steps=2, llm_calls=3, retries=1, usage=usage),
        _result("b", latency_ms=9000, rate_limit_wait_ms=5000, steps=4, llm_calls=4, usage=usage),
    ]
    ops = _summary(results, [_case("a"), _case("b")]).operational
    assert (ops.latency_p50_ms, ops.latency_p95_ms) == (1000, 9000)
    assert (ops.active_latency_p50_ms, ops.active_latency_p95_ms) == (1000, 4000)
    assert (ops.avg_steps, ops.llm_calls, ops.retries) == (3.0, 7, 1)
    assert ops.usage == TokenUsage(prompt=20, output=4, thoughts=2)
    assert percentile(range(1, 21), 0.95) == 19
    assert percentile([], 0.5) == 0


def test_partial_run_is_reported_and_has_its_own_exit_code() -> None:
    summary = _summary([_result("a")], [_case("a"), _case("b")])
    assert summary.pending_cases == ["b"]
    assert summary.exit_code == 2
    report = render_report(summary, [_result("a")])
    assert "Reporte parcial" in report
    assert "--resume r1" in report


def test_report_shows_targets_and_findings() -> None:
    results = [_result("a", answer="Son 10 días", retrieved_chunk_ids=[1], cited_chunk_ids=[1])]
    summary = _summary(results, [_case("a")])
    report = render_report(summary, results)
    assert "| RBAC & Tenant Isolation Compliance | 100.0% | 100% | ✅ |" in report
    assert "| Answer Fact Coverage | 50.0% | ≥ 85% | ❌ |" in report
    assert "ancla no recuperada: catalogo → «ALM-1»" in report
    assert "falta el hecho /(?i)alm-1/" in report
    assert "> Son 10 días" in report


def test_select_cases_combines_filters() -> None:
    cases = [_case("a"), _case("b", tag="codes"), _case("c", tag="codes")]
    assert [c.id for c in select_cases(cases, tags=["codes", "rbac"], limit=1)] == ["b"]
    assert [c.id for c in select_cases(cases, ids=["c", "a"])] == ["a", "c"]
    with pytest.raises(EvalConfigError, match="inexistentes: z"):
        select_cases(cases, ids=["z"])
    with pytest.raises(EvalConfigError, match="Ningún caso"):
        select_cases(cases, workspace="otro")
