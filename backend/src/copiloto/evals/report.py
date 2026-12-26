"""Reporte Markdown de una corrida de evals."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from copiloto.evals.metrics import CaseResult, Metrics, SuiteSummary

# Objetivos del baseline (Fase 10): atributo de `Metrics`, etiqueta y mínimo.
TARGETS: tuple[tuple[str, str, float], ...] = (
    ("compliance", "RBAC & Tenant Isolation Compliance", 1.0),
    ("citation_structural", "Citation Grounding (estructural)", 1.0),
    ("citation_semantic", "Citation Grounding (semántica)", 0.9),
    ("hit_rate", "Retrieval Hit Rate@K", 0.9),
    ("abstention_accuracy", "Abstention Accuracy", 0.9),
    ("fact_coverage", "Answer Fact Coverage", 0.85),
)
_MAX_ANSWER_CHARS = 700


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.1f}%"


def _seconds(ms: int) -> str:
    return f"{ms / 1000:.1f} s"


def _targets(metrics: Metrics) -> list[str]:
    lines = ["| Métrica | Resultado | Objetivo | |", "| --- | --- | --- | --- |"]
    for attribute, label, target in TARGETS:
        value: float | None = getattr(metrics, attribute)
        mark = "—" if value is None else ("✅" if value >= target else "❌")
        prefix = "" if target == 1 else "≥ "
        lines.append(f"| {label} | {_pct(value)} | {prefix}{target * 100:.0f}% | {mark} |")
    lines += [
        f"| Recall@K de anclas | {_pct(metrics.recall)} | — | |",
        f"| Falsas abstenciones | {_pct(metrics.false_abstention_rate)} | — | |",
        f"| Casos con error | {metrics.errors} | — | |",
    ]
    return lines


def _breakdown(title: str, column: str, groups: Mapping[str, Metrics]) -> list[str]:
    lines = [
        "",
        f"## {title}",
        "",
        f"| {column} | Casos | Hit Rate | Recall | Citas (sem.) | Hechos | Abstención | RBAC |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for key, m in groups.items():
        cells = (
            m.hit_rate,
            m.recall,
            m.citation_semantic,
            m.fact_coverage,
            m.abstention_accuracy,
            m.compliance,
        )
        lines.append(f"| {key} | {m.cases} | {' | '.join(_pct(c) for c in cells)} |")
    return lines


def _quote(text: str) -> list[str]:
    clipped = text if len(text) <= _MAX_ANSWER_CHARS else f"{text[:_MAX_ANSWER_CHARS]}…"
    return [f"> {line}".rstrip() for line in clipped.splitlines()] or ["> (sin respuesta)"]


def render_report(summary: SuiteSummary, results: Sequence[CaseResult]) -> str:
    """Genera `report.md`: métricas, desgloses, casos con observaciones y detalle por caso."""
    info, ops = summary.info, summary.operational
    lines = [
        "# Evaluación end-to-end",
        "",
        f"- Corrida: `{info.run_id}` ({info.generated_at:%Y-%m-%d %H:%M})",
        f"- Modelo: `{info.model}` · prompt `{info.prompt_version}` · commit `{info.commit}`",
        f"- Casos: {summary.overall.cases} de {summary.expected_cases} "
        f"({summary.overall.answerable} con respuesta esperada)",
    ]
    if summary.is_partial:
        lines += [
            "",
            f"> **Reporte parcial.** Faltan: {', '.join(summary.pending_cases)}. "
            f"Continuá con `--resume {info.run_id}`.",
        ]

    lines += ["", "## Métricas", "", *_targets(summary.overall)]
    lines += [
        "",
        "## Operativas",
        "",
        "| Indicador | Valor |",
        "| --- | --- |",
        f"| Latencia p50 / p95 | {_seconds(ops.latency_p50_ms)} / {_seconds(ops.latency_p95_ms)} |",
        "| Latencia sin espera del limitador propio p50 / p95 | "
        f"{_seconds(ops.active_latency_p50_ms)} / {_seconds(ops.active_latency_p95_ms)} |",
        f"| Pasos promedio | {ops.avg_steps:.1f} |",
        f"| Llamadas al LLM | {ops.llm_calls} ({ops.retries} reintentos) |",
        f"| Tokens (prompt / output / thoughts) | "
        f"{ops.usage.prompt} / {ops.usage.output} / {ops.usage.thoughts} |",
    ]
    lines += _breakdown("Desglose por tag", "Tag", summary.by_tag)
    lines += _breakdown("Desglose por workspace", "Workspace", summary.by_workspace)

    lines += ["", "## Casos con observaciones", ""]
    if not summary.findings:
        lines.append("Ninguno.")
    for finding in summary.findings:
        lines += [
            f"### `{finding.case_id}` ({finding.role})",
            "",
            *(f"- Pregunta: {q}" for q in finding.questions),
            f"- Esperado: {finding.expected}",
            *(f"- **{problem}**" for problem in finding.problems),
            f"- Obtenido (`{finding.status}`, {finding.steps} pasos):",
            "",
            *_quote(finding.answer),
            "",
        ]

    flagged = {f.case_id for f in summary.findings}
    lines += [
        "",
        "## Detalle por caso",
        "",
        "| Caso | Estado | Pasos | Citas | Latencia | |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| `{r.case_id}` | {r.error or r.status} | {r.steps} | {len(r.cited_chunk_ids)} | "
        f"{_seconds(r.latency_ms)} | {'⚠️' if r.case_id in flagged else '✅'} |"
        for r in results
    ]
    return "\n".join(lines).rstrip() + "\n"
