"""Ejecución de los evals: el mismo `AgentRunner` del API, con guardado incremental."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import subprocess
import time
from collections.abc import Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from google.genai import types
from pydantic import BaseModel

from copiloto.agent.events import AnswerFinal, RunError
from copiloto.agent.prompts import PROMPT_VERSION
from copiloto.agent.runner import AgentRunner
from copiloto.agent.state import HistoryTurn, TurnState
from copiloto.agent.tools.base import ToolContext, ToolResult
from copiloto.agent.tools.registry import ToolRegistry
from copiloto.db.pool import AsyncPool
from copiloto.domain.errors import EvalConfigError
from copiloto.evals.cases import EvalCase
from copiloto.evals.metrics import AnchorIndex, CaseResult, ChunkTruth, text_violations
from copiloto.evals.retrieval_eval import check_embedding_model, resolve_case_scope
from copiloto.llm.protocol import Embedder, LLMClient, TokenUsage
from copiloto.repositories.chunks import ChunkRepository
from copiloto.repositories.documents import DocumentRepository
from copiloto.repositories.workspaces import WorkspaceRepository
from copiloto.retrieval.hybrid import HybridSearcher
from copiloto.settings import REPO_ROOT, AgentSettings

logger = logging.getLogger(__name__)

RESULTS_FILE = "results.jsonl"
MANIFEST_FILE = "run.json"
QUOTA_ERROR = "quota_exhausted"
TOOL_ERROR = "tool_error"

OnResult = Callable[[EvalCase, CaseResult], None]


class RunManifest(BaseModel):
    """Condiciones de la corrida: retomarla con otras mezclaría resultados no comparables."""

    model: str
    prompt_version: str
    corpus: str
    commit: str


@dataclass(frozen=True, slots=True)
class CorpusTruth:
    """Contenido real de la base y huella para detectar una recarga de seeds."""

    anchors: AnchorIndex
    fingerprint: str


@dataclass(frozen=True, slots=True)
class EvalDependencies:
    """Dependencias de la corrida: las mismas piezas que usa el API."""

    pool: AsyncPool
    llm: LLMClient
    embedder: Embedder
    agent: AgentSettings
    truth: CorpusTruth


class RecordingRegistry(ToolRegistry):
    """Registro que guarda, tal cual, lo que las herramientas le devolvieron al modelo."""

    def __init__(self, tools: Sequence[Any]) -> None:
        super().__init__(tools)
        self.outputs: list[str] = []
        self.failed = False

    async def dispatch(self, call: types.FunctionCall, ctx: ToolContext) -> ToolResult:
        """Despacha y registra el resultado que recibe el modelo."""
        result = await super().dispatch(call, ctx)
        self.outputs.append(json.dumps(result.for_llm(), ensure_ascii=False))
        self.failed = self.failed or result.error == "internal_error"
        return result


async def load_corpus_truth(owner_dsn: str) -> CorpusTruth:
    """Lee todos los chunks como `app_owner`, sin RLS: es la verdad independiente del agente."""
    async with await psycopg.AsyncConnection.connect(owner_dsn) as conn:
        cur = await conn.execute(
            """
            SELECT c.id, w.slug, d.slug, d.allowed_roles, c.content
            FROM chunks c
            JOIN documents d ON d.id = c.document_id
            JOIN workspaces w ON w.id = c.workspace_id
            ORDER BY c.id
            """
        )
        rows = await cur.fetchall()
    digest = hashlib.sha256()
    chunks: dict[int, ChunkTruth] = {}
    for chunk_id, workspace, document, roles, content in rows:
        digest.update(f"{chunk_id}|{workspace}|{document}|{sorted(roles)}|{content}\n".encode())
        chunks[chunk_id] = ChunkTruth(workspace, document, frozenset(roles), content)
    return CorpusTruth(AnchorIndex(chunks), digest.hexdigest()[:16])


def case_fingerprint(case: EvalCase) -> str:
    """Huella de lo que se ejecuta; corregir `expect` no obliga a repetir el caso."""
    executed = [case.workspace, case.role, *(t.question for t in case.turns)]
    return hashlib.sha256(json.dumps(executed).encode()).hexdigest()[:12]


async def run_case(case: EvalCase, deps: EvalDependencies) -> CaseResult:
    """Ejecuta los turnos del caso como una misma conversación."""
    workspace, scope = await resolve_case_scope(WorkspaceRepository(deps.pool), case)
    await check_embedding_model(deps.pool, scope, deps.embedder.model_id)
    registry = RecordingRegistry.default()
    runner = AgentRunner(deps.llm, registry, deps.agent)
    searcher = HybridSearcher(deps.pool, deps.embedder)

    history: list[HistoryTurn] = []
    turn = TurnState()
    final: AnswerFinal | None = None
    error: str | None = None
    latency_ms = 0
    touched: set[int] = set()
    usage = TokenUsage()
    llm_calls = retries = 0

    for item in case.turns:
        turn, final = TurnState(), None
        ctx = ToolContext(
            scope=scope,
            workspace_name=workspace.name,
            searcher=searcher,
            chunks=ChunkRepository(deps.pool),
            documents=DocumentRepository(deps.pool),
            turn=turn,
        )
        started = time.perf_counter()
        async with aclosing(runner.run(question=item.question, history=history, ctx=ctx)) as events:
            async for event in events:
                if isinstance(event, AnswerFinal):
                    final = event
                elif isinstance(event, RunError):
                    error = event.code
        latency_ms = round((time.perf_counter() - started) * 1000)

        touched |= turn.retrieved.keys()
        touched |= {i for step in turn.steps for tool in step.tools for i in tool.chunk_ids}
        usage += turn.usage
        turn_retries = sum(step.retries for step in turn.steps)
        retries += turn_retries
        llm_calls += len(turn.steps) + turn_retries
        if final is None:
            break
        history.append(HistoryTurn(question=item.question, answer=final.answer))

    if error is None and registry.failed:
        # Abstenerse porque falló una búsqueda no es una abstención correcta.
        error = TOOL_ERROR
    answer = final.answer if final is not None else ""
    outputs = "\n".join(registry.outputs)
    return CaseResult(
        case_id=case.id,
        fingerprint=case_fingerprint(case),
        answer=answer,
        abstained=final is not None and final.abstained,
        status=final.status if final is not None else "error",
        retrieved_chunk_ids=sorted(turn.retrieved),
        cited_chunk_ids=[c.chunk_id for c in final.citations] if final is not None else [],
        latency_ms=latency_ms,
        rate_limit_wait_ms=round(sum(s.rate_limit_wait_s for s in turn.steps) * 1000),
        steps=len(turn.steps),
        tool_outputs_text=outputs,
        violations=[
            *deps.truth.anchors.violations(case, touched),
            *text_violations(case, answer, outputs),
        ],
        usage=usage,
        llm_calls=llm_calls,
        retries=retries,
        error=error,
    )


def load_results(out_dir: Path) -> dict[str, CaseResult]:
    """Lee el JSONL; si un caso se repitió, vale la última ejecución."""
    path = out_dir / RESULTS_FILE
    if not path.is_file():
        return {}
    lines = path.read_text(encoding="utf-8").splitlines()
    results = [CaseResult.model_validate_json(line) for line in lines if line.strip()]
    return {r.case_id: r for r in results}


def _is_done(case: EvalCase, result: CaseResult | None) -> bool:
    """Se repiten los casos con error, salvo que hayan registrado una violación."""
    if result is None or result.fingerprint != case_fingerprint(case):
        return False
    return result.error is None or bool(result.violations)


def load_manifest(out_dir: Path) -> RunManifest:
    """Lee las condiciones con las que empezó la corrida."""
    path = out_dir / MANIFEST_FILE
    if not path.is_file():
        raise EvalConfigError(f"No existe una corrida para retomar en {out_dir}")
    return RunManifest.model_validate_json(path.read_text(encoding="utf-8"))


def _prepare(out_dir: Path, manifest: RunManifest, *, resume: bool) -> None:
    if resume:
        previous = load_manifest(out_dir)
        changed = [
            name
            for name in ("model", "prompt_version", "corpus")
            if getattr(previous, name) != getattr(manifest, name)
        ]
        if changed:
            raise EvalConfigError(
                f"No se puede retomar {out_dir.name}: cambió {', '.join(changed)}. "
                "Iniciá una corrida nueva."
            )
        return
    out_dir.mkdir(parents=True)
    (out_dir / MANIFEST_FILE).write_text(
        manifest.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )


async def run_suite(
    cases: Sequence[EvalCase],
    deps: EvalDependencies,
    *,
    model: str,
    out_dir: Path,
    sleep_s: float,
    resume: bool,
    on_result: OnResult | None = None,
) -> list[CaseResult]:
    """Ejecuta los casos pendientes y guarda cada resultado apenas termina.

    Si se agota la cuota diaria corta sin registrar el caso en curso, que queda pendiente para
    `resume`. Devuelve los resultados disponibles de los casos pedidos, en su orden.
    """
    manifest = RunManifest(
        model=model,
        prompt_version=PROMPT_VERSION,
        corpus=deps.truth.fingerprint,
        commit=git_commit(),
    )
    _prepare(out_dir, manifest, resume=resume)
    results = load_results(out_dir)
    pending = [c for c in cases if not _is_done(c, results.get(c.id))]
    for case in pending:
        results.pop(case.id, None)

    for index, case in enumerate(pending):
        if index and sleep_s > 0:
            await asyncio.sleep(sleep_s)
        result = await run_case(case, deps)
        if result.error == QUOTA_ERROR and not result.violations:
            logger.warning("Cuota diaria agotada en %s: se corta la corrida", case.id)
            break
        with (out_dir / RESULTS_FILE).open("a", encoding="utf-8") as file:
            file.write(result.model_dump_json() + "\n")
        results[case.id] = result
        if on_result is not None:
            on_result(case, result)
        if result.error == QUOTA_ERROR:
            break
    return [results[c.id] for c in cases if c.id in results]


def git_commit() -> str:
    """Commit actual, con sufijo `-dirty` si hay cambios sin commitear."""
    try:
        done = subprocess.run(
            ["git", "describe", "--always", "--dirty", "--exclude=*"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return "desconocido"
    return done.stdout.strip()
