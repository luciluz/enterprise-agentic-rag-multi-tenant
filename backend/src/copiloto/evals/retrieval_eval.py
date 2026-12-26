"""Ablación de retrieval: compara cada canal con la fusión híbrida, sin modelo de chat."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from copiloto.db.pool import AsyncPool
from copiloto.db.session import scoped
from copiloto.domain.context import TenantScope
from copiloto.domain.errors import EvalConfigError, InvalidRoleError, WorkspaceNotFoundError
from copiloto.domain.models import WorkspaceRecord
from copiloto.evals.cases import Anchor, EvalCase
from copiloto.llm.protocol import Embedder
from copiloto.repositories.chunks import ChunkRepository
from copiloto.repositories.workspaces import WorkspaceRepository
from copiloto.retrieval.hybrid import HybridSearcher

CHANNELS: tuple[str, ...] = ("semantic", "lexical", "code", "hybrid")
_LABELS = {
    "semantic": "Vectorial",
    "lexical": "Léxico (FTS)",
    "code": "Códigos",
    "hybrid": "**Híbrido (RRF)**",
}


@dataclass(frozen=True, slots=True)
class CaseResult:
    """Anclas encontradas por canal para un caso."""

    case: EvalCase
    found: Mapping[str, tuple[bool, ...]]

    def hit(self, channel: str) -> bool:
        """Indica si el canal recuperó al menos un ancla."""
        return any(self.found[channel])

    def recall(self, channel: str) -> float:
        """Proporción de anclas recuperadas por el canal."""
        flags = self.found[channel]
        return sum(flags) / len(flags)


def match_anchors(
    anchors: Sequence[Anchor], retrieved: Sequence[tuple[str, str]]
) -> tuple[bool, ...]:
    """Marca qué anclas aparecen en los pares (document_slug, content) recuperados."""
    return tuple(any(a.matches(slug, content) for slug, content in retrieved) for a in anchors)


def hit_rate(results: Sequence[CaseResult], channel: str) -> float:
    """Proporción de casos con al menos un ancla recuperada."""
    return sum(r.hit(channel) for r in results) / len(results) if results else 0.0


def mean_recall(results: Sequence[CaseResult], channel: str) -> float:
    """Promedio del recall de anclas por caso."""
    return sum(r.recall(channel) for r in results) / len(results) if results else 0.0


async def evaluate_retrieval(
    pool: AsyncPool,
    embedder: Embedder,
    cases: Sequence[EvalCase],
    *,
    top_k: int = 6,
) -> list[CaseResult]:
    """Ejecuta los cuatro modos de búsqueda sobre la primera pregunta de cada caso answerable."""
    workspaces = WorkspaceRepository(pool)
    chunks = ChunkRepository(pool)
    searcher = HybridSearcher(pool, embedder)
    results: list[CaseResult] = []

    for case in cases:
        if not case.expect.answerable:
            continue
        _, scope = await resolve_case_scope(workspaces, case)
        await check_embedding_model(pool, scope, embedder.model_id)

        found: dict[str, tuple[bool, ...]] = {}
        for channel in CHANNELS:
            ids = await searcher.search_channel(scope, case.turns[0].question, channel, top_k)
            visible = await chunks.get_visible(scope, ids)
            found[channel] = match_anchors(
                case.expect.sources,
                [(c.document_slug, c.content) for c in visible.values()],
            )
        results.append(CaseResult(case=case, found=found))
    return results


async def resolve_case_scope(
    workspaces: WorkspaceRepository, case: EvalCase
) -> tuple[WorkspaceRecord, TenantScope]:
    """Busca el workspace del caso y valida que el rol le pertenezca."""
    workspace = await workspaces.get_by_slug(case.workspace)
    if workspace is None:
        raise WorkspaceNotFoundError(
            f"No existe el workspace '{case.workspace}'. Ejecutá make seed."
        )
    if case.role not in {r.key for r in await workspaces.list_roles(workspace.id)}:
        raise InvalidRoleError(f"El caso '{case.id}' usa el rol inexistente '{case.role}'.")
    return workspace, TenantScope(workspace_id=workspace.id, role=case.role)


async def check_embedding_model(pool: AsyncPool, scope: TenantScope, model_id: str) -> None:
    """Evita comparar vectores de queries y documentos generados por modelos distintos."""
    async with scoped(pool, scope) as conn:
        cur = await conn.execute(
            """
            SELECT DISTINCT embedding_model
            FROM chunks
            WHERE workspace_id = %s AND allowed_roles && %s::text[]
            """,
            (scope.workspace_id, [scope.role]),
        )
        models = {str(row[0]) for row in await cur.fetchall()}
    if models != {model_id}:
        raise EvalConfigError(
            f"Los chunks usan embeddings {sorted(models)} y la evaluación usa '{model_id}'. "
            "Volvé a cargar los seeds con el mismo modelo."
        )


def render_report(
    results: Sequence[CaseResult],
    *,
    top_k: int,
    embedding_model: str,
    generated_at: datetime,
) -> str:
    """Genera el reporte Markdown con métricas globales, por tag y fallos del híbrido."""
    lines = [
        "# Ablación de retrieval",
        "",
        f"- Fecha: {generated_at:%Y-%m-%d %H:%M}",
        f"- Modelo de embeddings: `{embedding_model}`",
        f"- Casos con respuesta: {len(results)}",
        "",
        "## Métricas globales",
        "",
        f"| Canal | Hit Rate@{top_k} | Recall@{top_k} |",
        "| --- | --- | --- |",
    ]
    lines += [
        f"| {_LABELS[ch]} | {hit_rate(results, ch):.2f} | {mean_recall(results, ch):.2f} |"
        for ch in CHANNELS
    ]

    lines += _breakdown("Desglose por tag", "Tag", results, top_k, lambda c: c.tags)
    lines += _breakdown(
        "Desglose por workspace", "Workspace", results, top_k, lambda c: [c.workspace]
    )

    lines += ["", "## Anclas no recuperadas por el híbrido", ""]
    misses = [
        f"- `{r.case.id}` ({r.case.role}): falta `{a.doc}` → «{a.contains}»"
        for r in results
        for a, ok in zip(r.case.expect.sources, r.found["hybrid"], strict=True)
        if not ok
    ]
    lines += misses or ["Ninguna."]
    return "\n".join(lines) + "\n"


def _breakdown(
    title: str,
    column: str,
    results: Sequence[CaseResult],
    top_k: int,
    keys_of: Callable[[EvalCase], Sequence[str]],
) -> list[str]:
    header = " | ".join(_LABELS[ch].strip("*") for ch in CHANNELS)
    lines = [
        "",
        f"## {title} (Hit Rate@{top_k})",
        "",
        f"| {column} | Casos | {header} |",
        "| --- | --- |" + " --- |" * len(CHANNELS),
    ]
    for key in sorted({k for r in results for k in keys_of(r.case)}):
        subset = [r for r in results if key in keys_of(r.case)]
        cells = " | ".join(f"{hit_rate(subset, ch):.2f}" for ch in CHANNELS)
        lines.append(f"| {key} | {len(subset)} | {cells} |")
    return lines
