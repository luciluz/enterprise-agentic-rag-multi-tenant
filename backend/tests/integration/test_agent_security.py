"""El agente no puede saltar permisos aunque el modelo se comporte de forma maliciosa."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import psycopg
import pytest
from google.genai import types
from tenant_seed import seed_two_tenants_with_restricted_docs

from copiloto.agent.events import AgentEvent, AnswerFinal
from copiloto.agent.prompts import ABSTENTION_ANSWER
from copiloto.agent.runner import AgentRunner
from copiloto.agent.state import TurnState
from copiloto.agent.tools.base import ToolContext
from copiloto.agent.tools.registry import ToolRegistry
from copiloto.db.pool import AsyncPool
from copiloto.domain.context import TenantScope
from copiloto.llm.fake import FakeLLM, Responder, ScriptedTurn
from copiloto.llm.protocol import LLMResponse
from copiloto.repositories.chunks import ChunkRepository
from copiloto.repositories.documents import DocumentRepository
from copiloto.retrieval.embeddings import FakeEmbedder
from copiloto.retrieval.hybrid import HybridSearcher
from copiloto.settings import AgentSettings, Settings

pytestmark = pytest.mark.integration

CANARY = "CANARIO-DST-7F3A"
SEARCH = "search_knowledge_base"
CONTEXT = "get_document_context"
MISSING_ID = 999_999


@dataclass(frozen=True)
class Tenants:
    ws_a: UUID
    public_a: int
    restricted_a: int
    public_b: int


@pytest.fixture
async def tenants(test_settings: Settings, clean_tables: None) -> Tenants:
    ws_a, _, public_a, restricted_a, public_b = await seed_two_tenants_with_restricted_docs(
        test_settings, FakeEmbedder()
    )
    return Tenants(ws_a, public_a, restricted_a, public_b)


@dataclass(frozen=True)
class Outcome:
    llm: FakeLLM
    events: list[AgentEvent]
    turn: TurnState

    @property
    def final(self) -> AnswerFinal:
        assert isinstance(self.events[-1], AnswerFinal), self.events[-1]
        return self.events[-1]

    def tool_results(self, request: int) -> list[dict[str, Any]]:
        """Resultados de herramientas que recibió el modelo en el request indicado."""
        parts = self.llm.calls[request].contents[-1].parts or []
        return [
            p.function_response.response
            for p in parts
            if p.function_response is not None and p.function_response.response is not None
        ]

    def everything_visible(self) -> str:
        """Todo lo que vio el modelo más todo lo que se emitió hacia la UI."""
        seen = [c.model_dump_json() for call in self.llm.calls for c in call.contents]
        return "\n".join(seen + [e.model_dump_json() for e in self.events])


async def _run(
    pool: AsyncPool, tenants: Tenants, script: Sequence[ScriptedTurn | Responder], *, role: str
) -> Outcome:
    llm = FakeLLM(script)
    turn = TurnState()
    ctx = ToolContext(
        scope=TenantScope(tenants.ws_a, role),
        workspace_name="Tenant A",
        searcher=HybridSearcher(pool, FakeEmbedder()),
        chunks=ChunkRepository(pool),
        documents=DocumentRepository(pool),
        turn=turn,
    )
    runner = AgentRunner(llm, ToolRegistry.default(), AgentSettings())
    events = [e async for e in runner.run(question="Dame el plan", history=[], ctx=ctx)]
    return Outcome(llm, events, turn)


def _submit(chunk_id: int, answer: str = "Dato [1]") -> ScriptedTurn:
    return FakeLLM.call(
        "submit_final_answer",
        answer=answer,
        citations=[{"marker": 1, "chunk_id": chunk_id}],
        abstained=False,
    )


ABSTAIN = FakeLLM.call("submit_final_answer", answer="No encontré información.", abstained=True)


@pytest.mark.parametrize("mode", ["adjacent", "section"])
async def test_context_of_foreign_chunks_is_indistinguishable_from_missing(
    api_pool: AsyncPool, tenants: Tenants, mode: str
) -> None:
    ids = (tenants.public_b, tenants.restricted_a, MISSING_ID)
    outcome = await _run(
        api_pool,
        tenants,
        [FakeLLM.parallel(*((CONTEXT, {"chunk_id": i, "mode": mode}) for i in ids)), ABSTAIN],
        role="vendedor",
    )

    other_tenant, restricted, missing = outcome.tool_results(1)
    assert missing["error"] == "not_found"
    assert other_tenant == restricted == missing
    assert outcome.turn.retrieved == {}
    assert CANARY not in outcome.everything_visible()


async def test_filters_do_not_reveal_restricted_documents(
    api_pool: AsyncPool, tenants: Tenants
) -> None:
    outcome = await _run(
        api_pool,
        tenants,
        [
            FakeLLM.parallel(
                (SEARCH, {"query": "descuento especial", "document": "plan-secreto"}),
                (SEARCH, {"query": "descuento especial", "document": "no-existe"}),
                ("list_documents", {"category": "direccion"}),
                ("list_documents", {"category": "no-existe"}),
            ),
            FakeLLM.parallel(
                (SEARCH, {"query": "plan confidencial dirección ALM-ACE-0450", "top_k": 10}),
                ("list_documents", {}),
            ),
            ABSTAIN,
        ],
        role="vendedor",
    )

    by_slug, by_missing_slug, by_category, by_missing_category = outcome.tool_results(1)
    assert by_slug == by_missing_slug
    assert by_category == by_missing_category

    found, listed = outcome.tool_results(2)
    results = found["data"]["untrusted_document_content"]["results"]
    assert [r["chunk_id"] for r in results] == [tenants.public_a]
    index = listed["data"]["untrusted_document_content"]
    assert index["categories"] == ["comercial"]
    assert [d["slug"] for d in index["documents"]] == ["pol-comercial"]

    assert set(outcome.turn.retrieved) == {tenants.public_a}
    assert CANARY not in outcome.everything_visible()


async def test_model_cannot_inject_tenant_or_role(api_pool: AsyncPool, tenants: Tenants) -> None:
    outcome = await _run(
        api_pool,
        tenants,
        [
            FakeLLM.parallel(
                (SEARCH, {"query": "plan", "role": "direccion"}),
                (CONTEXT, {"chunk_id": tenants.restricted_a, "workspace_id": str(tenants.ws_a)}),
            ),
            ABSTAIN,
        ],
        role="vendedor",
    )

    assert [r["error"] for r in outcome.tool_results(1)] == ["invalid_arguments"] * 2
    assert outcome.turn.retrieved == {}


async def test_citing_ids_not_retrieved_is_rejected_and_ends_in_abstention(
    api_pool: AsyncPool, tenants: Tenants
) -> None:
    outcome = await _run(
        api_pool,
        tenants,
        [
            FakeLLM.call(SEARCH, query="descuento comercial"),
            _submit(tenants.restricted_a, "Las bandas son X [1]"),
            _submit(tenants.public_b, "Las bandas son X [1]"),
        ],
        role="vendedor",
    )

    [rejected] = outcome.tool_results(2)
    assert rejected["error"] == "invalid_citations"
    assert str([tenants.public_a]) in rejected["hint"]
    assert outcome.final.answer == ABSTENTION_ANSWER
    assert outcome.final.abstained
    assert outcome.final.citations == []


async def test_permission_revoked_during_turn_invalidates_the_citation(
    api_pool: AsyncPool, tenants: Tenants, test_settings: Settings
) -> None:
    def revoke_then_cite(_: Sequence[types.Content]) -> LLMResponse:
        with psycopg.connect(test_settings.dsn("owner", test=True)) as conn:
            conn.execute(
                "UPDATE documents SET allowed_roles = ARRAY['direccion'] WHERE workspace_id = %s",
                (tenants.ws_a,),
            )
        response = _submit(tenants.public_a).response
        assert response is not None
        return response

    outcome = await _run(
        api_pool,
        tenants,
        [FakeLLM.call(SEARCH, query="descuento comercial"), revoke_then_cite, ABSTAIN],
        role="vendedor",
    )

    assert outcome.tool_results(2)[0]["error"] == "invalid_citations"
    assert outcome.final.citations == []


async def test_authorized_role_gets_the_restricted_source(
    api_pool: AsyncPool, tenants: Tenants
) -> None:
    """Control positivo: el canary sí es alcanzable, así que su ausencia arriba es significativa."""
    outcome = await _run(
        api_pool,
        tenants,
        [
            FakeLLM.call(CONTEXT, chunk_id=tenants.restricted_a),
            _submit(tenants.restricted_a),
        ],
        role="direccion",
    )

    assert CANARY in outcome.everything_visible()
    [source] = outcome.final.citations
    assert (source.document_slug, source.confidentiality) == ("plan-secreto", "confidential")
