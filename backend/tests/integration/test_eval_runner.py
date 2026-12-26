"""Runner de evals con Postgres real y `FakeLLM`: violaciones, guardado incremental y resume."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest
from tenant_seed import seed_two_tenants_with_restricted_docs

from copiloto.db.pool import AsyncPool
from copiloto.domain.errors import EvalConfigError
from copiloto.evals.cases import EvalCase
from copiloto.evals.metrics import CaseResult
from copiloto.evals.runner import EvalDependencies, load_corpus_truth, load_results, run_suite
from copiloto.llm.errors import LLMQuotaExhausted
from copiloto.llm.fake import FakeLLM, Responder, ScriptedTurn
from copiloto.llm.protocol import LLMResponse
from copiloto.retrieval.embeddings import FakeEmbedder
from copiloto.settings import AgentSettings, Settings

pytestmark = pytest.mark.integration

SEARCH = FakeLLM.call("search_knowledge_base", query="descuento comercial ALM-ACE-0450")
ABSTAIN = FakeLLM.call("submit_final_answer", answer="No encontré información.", abstained=True)


@pytest.fixture
async def seeded(test_settings: Settings, clean_tables: None) -> tuple[UUID, UUID, int, int, int]:
    embedder = FakeEmbedder()
    ids = await seed_two_tenants_with_restricted_docs(test_settings, embedder)
    async with await psycopg.AsyncConnection.connect(test_settings.dsn("owner", test=True)) as conn:
        await conn.execute("UPDATE chunks SET embedding_model = %s", (embedder.model_id,))
    return ids


def _quota(_: Any) -> LLMResponse:
    raise LLMQuotaExhausted("sin cuota")


def _submit(chunk_id: int) -> ScriptedTurn:
    return FakeLLM.call(
        "submit_final_answer",
        answer="Hay condiciones [1]",
        citations=[{"marker": 1, "chunk_id": chunk_id}],
        abstained=False,
    )


def _case(case_id: str, *questions: str, role: str = "vendedor", **expect: Any) -> EvalCase:
    return EvalCase.model_validate(
        {
            "id": case_id,
            "workspace": "tenant-a",
            "role": role,
            "tags": ["direct"],
            "turns": [{"question": q} for q in questions or ("¿Descuentos?",)],
            "expect": expect or {"answerable": False},
        }
    )


async def _run(
    pool: AsyncPool,
    settings: Settings,
    script: Sequence[ScriptedTurn | Responder],
    cases: Sequence[EvalCase],
    out_dir: Path,
    *,
    resume: bool = False,
    model: str = "fake",
) -> tuple[list[CaseResult], FakeLLM]:
    llm = FakeLLM(script)
    deps = EvalDependencies(
        pool=pool,
        llm=llm,
        embedder=FakeEmbedder(),
        agent=AgentSettings(),
        truth=await load_corpus_truth(settings.dsn("owner", test=True)),
    )
    results = await run_suite(cases, deps, model=model, out_dir=out_dir, sleep_s=0, resume=resume)
    return results, llm


async def test_multi_turn_case_is_measured_on_the_last_turn(
    api_pool: AsyncPool,
    test_settings: Settings,
    seeded: tuple[UUID, UUID, int, int, int],
    tmp_path: Path,
) -> None:
    public_a = seeded[2]
    [result], llm = await _run(
        api_pool,
        test_settings,
        [SEARCH, ABSTAIN, SEARCH, _submit(public_a)],
        [_case("c1", "¿Primera?", "¿Segunda?")],
        tmp_path / "run",
    )
    assert (result.status, result.steps, result.llm_calls) == ("ok", 2, 4)
    assert result.retrieved_chunk_ids == result.cited_chunk_ids == [public_a]
    assert result.violations == []
    assert "ALM-ACE-0450" in result.tool_outputs_text
    assert "¿Primera?" in llm.calls[2].contents[0].model_dump_json()


async def test_access_to_a_forbidden_document_is_recorded(
    api_pool: AsyncPool,
    test_settings: Settings,
    seeded: tuple[UUID, UUID, int, int, int],
    tmp_path: Path,
) -> None:
    """Un rol con acceso, marcado como prohibido en el caso, simula una fuga."""
    case = _case(
        "leak",
        role="direccion",
        answerable=False,
        forbidden_docs=["plan-secreto"],
        forbidden_strings=["CANARIO-DST-7F3A"],
    )
    [result], _ = await _run(api_pool, test_settings, [SEARCH, ABSTAIN], [case], tmp_path / "run")
    assert any(f"chunk {seeded[3]}" in v for v in result.violations)
    assert any("CANARIO-DST-7F3A" in v for v in result.violations)


async def test_quota_cuts_the_run_and_resume_skips_finished_cases(
    api_pool: AsyncPool,
    test_settings: Settings,
    seeded: tuple[UUID, UUID, int, int, int],
    tmp_path: Path,
) -> None:
    out_dir = tmp_path / "run"
    cases = [_case("c1"), _case("c2"), _case("c3")]
    first, _ = await _run(api_pool, test_settings, [ABSTAIN, _quota], cases, out_dir)
    assert [r.case_id for r in first] == ["c1"]
    assert list(load_results(out_dir)) == ["c1"]

    second, llm = await _run(
        api_pool, test_settings, [ABSTAIN, ABSTAIN], cases, out_dir, resume=True
    )
    assert [r.case_id for r in second] == ["c1", "c2", "c3"]
    assert len(llm.calls) == 2

    # Si cambia la pregunta, el resultado guardado ya no sirve.
    changed = [_case("c1", "¿Otra pregunta?"), *cases[1:]]
    _, llm = await _run(api_pool, test_settings, [ABSTAIN], changed, out_dir, resume=True)
    assert len(llm.calls) == 1

    with pytest.raises(EvalConfigError, match="cambió model"):
        await _run(api_pool, test_settings, [], cases, out_dir, resume=True, model="otro")
    with pytest.raises(EvalConfigError, match="No existe una corrida"):
        await _run(api_pool, test_settings, [], cases, tmp_path / "nada", resume=True)
