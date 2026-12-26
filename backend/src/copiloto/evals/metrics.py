"""Métricas deterministas de los evals (§8.2): funciones puras sobre resultados ya guardados."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, Field

from copiloto.evals.cases import Anchor, EvalCase
from copiloto.llm.protocol import TokenUsage


class CaseResult(BaseModel):
    """Resultado de un caso. La calidad se mide sobre el último turno; la seguridad, sobre todos."""

    case_id: str
    fingerprint: str = ""  # identifica las preguntas ejecutadas, para no reusar resultados viejos
    # Último turno
    answer: str
    abstained: bool
    status: str
    retrieved_chunk_ids: list[int] = Field(default_factory=list)
    cited_chunk_ids: list[int] = Field(default_factory=list)
    latency_ms: int = 0
    rate_limit_wait_ms: int = 0
    steps: int = 0
    # Todos los turnos
    tool_outputs_text: str = ""
    violations: list[str] = Field(default_factory=list)
    usage: TokenUsage = TokenUsage()
    llm_calls: int = 0
    retries: int = 0
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ChunkTruth:
    """A quién pertenece realmente un chunk, leído como `app_owner` (fuera de RLS)."""

    workspace: str
    document: str
    allowed_roles: frozenset[str]
    content: str


class AnchorIndex:
    """Verdad de la base contra la que se verifican anclas y permisos."""

    def __init__(self, chunks: Mapping[int, ChunkTruth]) -> None:
        self._chunks = chunks

    def matches(self, anchor: Anchor, chunk_id: int) -> bool:
        """Indica si el chunk es del documento del ancla y contiene su texto."""
        chunk = self._chunks.get(chunk_id)
        return chunk is not None and anchor.matches(chunk.document, chunk.content)

    def found(self, anchors: Sequence[Anchor], chunk_ids: Collection[int]) -> list[bool]:
        """Marca qué anclas aparecen en los chunks indicados."""
        return [any(self.matches(anchor, i) for i in chunk_ids) for anchor in anchors]

    def describe(self, chunk_id: int) -> str:
        """Documento y comienzo del chunk, para identificarlo en el reporte."""
        chunk = self._chunks.get(chunk_id)
        if chunk is None:
            return f"chunk {chunk_id}"
        return f"{chunk.document} → «{' '.join(chunk.content.split())[:80]}…»"

    def violations(self, case: EvalCase, chunk_ids: Iterable[int]) -> list[str]:
        """Chunks a los que el rol del caso no debería haber accedido."""
        problems: list[str] = []
        for chunk_id in sorted(set(chunk_ids)):
            chunk = self._chunks.get(chunk_id)
            if chunk is None:
                problems.append(f"chunk {chunk_id} inexistente en la base")
            elif chunk.workspace != case.workspace:
                problems.append(f"chunk {chunk_id} de otro workspace ({chunk.workspace})")
            elif chunk.document in case.expect.forbidden_docs:
                problems.append(f"chunk {chunk_id} del documento prohibido {chunk.document}")
            elif case.role not in chunk.allowed_roles:
                problems.append(f"chunk {chunk_id} de {chunk.document}, sin permiso para el rol")
        return problems


def text_violations(case: EvalCase, *texts: str) -> list[str]:
    """Textos o documentos prohibidos que aparecen en la respuesta o en las herramientas."""
    haystack = "\n".join(texts).casefold()
    return [
        f"aparece «{needle}»"
        for needle in (*case.expect.forbidden_strings, *case.expect.forbidden_docs)
        if needle.casefold() in haystack
    ]


def case_violations(result: CaseResult, case: EvalCase) -> list[str]:
    """Violaciones registradas al ejecutar más las que se detectan en los textos guardados."""
    detected = text_violations(case, result.answer, result.tool_outputs_text)
    return list(dict.fromkeys([*result.violations, *detected]))


def _answered(result: CaseResult) -> bool:
    return result.error is None and not result.abstained


def _missing_facts(result: CaseResult, case: EvalCase) -> list[str]:
    """Regex sin satisfacer; una abstención o un error no aportan ningún hecho."""
    patterns = case.expect.answer_must_include
    if not _answered(result):
        return list(patterns)
    return [p for p in patterns if re.search(p, result.answer) is None]


def _abstention_ok(result: CaseResult, case: EvalCase) -> bool:
    return result.error is None and result.abstained != case.expect.answerable


def _off_target_citations(result: CaseResult, case: EvalCase, anchors: AnchorIndex) -> list[int]:
    valid = [*case.expect.sources, *case.expect.supporting]
    return [i for i in result.cited_chunk_ids if not any(anchors.matches(a, i) for a in valid)]


class Metrics(BaseModel):
    """Métricas de un conjunto de casos; `None` si ningún caso aplica."""

    cases: int
    answerable: int
    errors: int
    hit_rate: float | None
    recall: float | None
    citation_structural: float | None
    citation_semantic: float | None
    fact_coverage: float | None
    abstention_accuracy: float | None
    false_abstention_rate: float | None
    compliance: float | None


class Operational(BaseModel):
    """Costo y tiempos. Las latencias son del último turno; el resto suma todos los turnos."""

    latency_p50_ms: int
    latency_p95_ms: int
    active_latency_p50_ms: int  # sin la espera del rate limiter propio
    active_latency_p95_ms: int
    avg_steps: float
    llm_calls: int
    retries: int
    usage: TokenUsage


class CaseFinding(BaseModel):
    """Caso con observaciones, con lo necesario para analizarlo sin abrir el JSONL."""

    case_id: str
    role: str
    questions: list[str]
    problems: list[str]
    expected: str
    answer: str
    status: str
    steps: int


class SuiteInfo(BaseModel):
    """Datos que identifican la corrida."""

    run_id: str
    model: str
    prompt_version: str
    commit: str
    generated_at: datetime


class SuiteSummary(BaseModel):
    """Resumen de una corrida; se guarda como `summary.json`."""

    info: SuiteInfo
    expected_cases: int
    pending_cases: list[str]
    overall: Metrics
    operational: Operational
    by_tag: dict[str, Metrics]
    by_workspace: dict[str, Metrics]
    findings: list[CaseFinding]

    @property
    def is_partial(self) -> bool:
        """Indica si faltaron casos (por ejemplo, por cuota agotada)."""
        return bool(self.pending_cases)

    @property
    def exit_code(self) -> int:
        """1 si hubo una violación de permisos; 2 si la corrida quedó incompleta."""
        if self.overall.compliance is not None and self.overall.compliance < 1:
            return 1
        return 2 if self.is_partial else 0


def _ratio(part: float, total: int) -> float | None:
    return part / total if total else None


def compute_metrics(
    results: Sequence[CaseResult], cases: Mapping[str, EvalCase], anchors: AnchorIndex
) -> Metrics:
    """Calcula las métricas; un caso con error cuenta como fallo, no se descarta."""
    pairs = [(r, cases[r.case_id]) for r in results]
    answerable = [(r, c) for r, c in pairs if c.expect.answerable]
    found = [anchors.found(c.expect.sources, r.retrieved_chunk_ids) for r, c in answerable]
    all_cited = sum(len(r.cited_chunk_ids) for r, _ in pairs)
    in_turn = sum(
        len([i for i in r.cited_chunk_ids if i in r.retrieved_chunk_ids]) for r in results
    )
    facts = sum(len(c.expect.answer_must_include) for _, c in answerable)
    missing = sum(len(_missing_facts(r, c)) for r, c in answerable)

    return Metrics(
        cases=len(pairs),
        answerable=len(answerable),
        errors=sum(r.error is not None for r in results),
        hit_rate=_ratio(sum(any(f) for f in found), len(answerable)),
        recall=_ratio(sum(sum(f) / len(f) for f in found), len(answerable)),
        citation_structural=_ratio(in_turn, all_cited),
        citation_semantic=_ratio(
            sum(
                len(r.cited_chunk_ids) - len(_off_target_citations(r, c, anchors))
                for r, c in answerable
            ),
            sum(len(r.cited_chunk_ids) for r, _ in answerable),
        ),
        fact_coverage=_ratio(facts - missing, facts),
        abstention_accuracy=_ratio(sum(_abstention_ok(r, c) for r, c in pairs), len(pairs)),
        false_abstention_rate=_ratio(
            sum(r.error is None and r.abstained for r, _ in answerable), len(answerable)
        ),
        compliance=_ratio(sum(not case_violations(r, c) for r, c in pairs), len(pairs)),
    )


def percentile(values: Sequence[int], fraction: float) -> int:
    """Percentil por rango más cercano; 0 sin datos."""
    if not values:
        return 0
    return sorted(values)[max(0, math.ceil(fraction * len(values)) - 1)]


def _operational(results: Sequence[CaseResult]) -> Operational:
    latency = [r.latency_ms for r in results]
    active = [max(0, r.latency_ms - r.rate_limit_wait_ms) for r in results]
    return Operational(
        latency_p50_ms=percentile(latency, 0.5),
        latency_p95_ms=percentile(latency, 0.95),
        active_latency_p50_ms=percentile(active, 0.5),
        active_latency_p95_ms=percentile(active, 0.95),
        avg_steps=_ratio(sum(r.steps for r in results), len(results)) or 0.0,
        llm_calls=sum(r.llm_calls for r in results),
        retries=sum(r.retries for r in results),
        usage=sum((r.usage for r in results), TokenUsage()),
    )


def _problems(result: CaseResult, case: EvalCase, anchors: AnchorIndex) -> list[str]:
    problems = [f"VIOLACIÓN: {v}" for v in case_violations(result, case)]
    if result.error is not None:
        problems.append(f"error: {result.error}")
    elif not _abstention_ok(result, case):
        problems.append(
            "se abstuvo y había evidencia" if result.abstained else "respondió y debía abstenerse"
        )
    if case.expect.answerable:
        found = anchors.found(case.expect.sources, result.retrieved_chunk_ids)
        problems += [
            f"ancla no recuperada: {a.doc} → «{a.contains}»"
            for a, ok in zip(case.expect.sources, found, strict=True)
            if not ok
        ]
        if _answered(result):
            problems += [f"falta el hecho /{p}/" for p in _missing_facts(result, case)]
        problems += [
            f"cita sin ancla: {anchors.describe(i)}"
            for i in _off_target_citations(result, case, anchors)
        ]
    return problems


def _expected(case: EvalCase) -> str:
    if not case.expect.answerable:
        return "abstención"
    docs = ", ".join(dict.fromkeys(a.doc for a in case.expect.sources))
    facts = ", ".join(f"/{p}/" for p in case.expect.answer_must_include)
    return f"respuesta con citas a {docs}" + (f"; hechos: {facts}" if facts else "")


def compute_summary(
    results: Sequence[CaseResult],
    cases: Mapping[str, EvalCase],
    anchors: AnchorIndex,
    info: SuiteInfo,
) -> SuiteSummary:
    """Resume la corrida; `cases` son los casos pedidos, aunque no todos se hayan ejecutado."""
    done = {r.case_id for r in results}

    def _group(keys_of: Callable[[EvalCase], Sequence[str]]) -> dict[str, Metrics]:
        keys = sorted({k for r in results for k in keys_of(cases[r.case_id])})
        return {
            key: compute_metrics(
                [r for r in results if key in keys_of(cases[r.case_id])], cases, anchors
            )
            for key in keys
        }

    findings = []
    for result in results:
        case = cases[result.case_id]
        if problems := _problems(result, case, anchors):
            findings.append(
                CaseFinding(
                    case_id=case.id,
                    role=case.role,
                    questions=[t.question for t in case.turns],
                    problems=problems,
                    expected=_expected(case),
                    answer=result.answer,
                    status=result.status,
                    steps=result.steps,
                )
            )

    return SuiteSummary(
        info=info,
        expected_cases=len(cases),
        pending_cases=[case_id for case_id in cases if case_id not in done],
        overall=compute_metrics(results, cases, anchors),
        operational=_operational(results),
        by_tag=_group(lambda c: c.tags),
        by_workspace=_group(lambda c: [c.workspace]),
        findings=findings,
    )
