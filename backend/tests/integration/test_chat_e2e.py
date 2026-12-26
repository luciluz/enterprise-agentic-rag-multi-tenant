"""API completa sobre PostgreSQL real, con FakeLLM y FakeEmbedder."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from google.genai import types
from httpx import ASGITransport, AsyncClient

from copiloto.api.app import create_app
from copiloto.db.pool import AsyncPool, DatabasePools
from copiloto.domain.context import RequestContext, TenantScope
from copiloto.ingestion.pipeline import IngestionPipeline
from copiloto.ingestion.worker import IngestionWorker
from copiloto.llm.fake import FakeLLM, Responder, ScriptedTurn
from copiloto.llm.protocol import LLMResponse
from copiloto.repositories.conversations import ConversationRepository
from copiloto.repositories.workspaces import WorkspaceRepository
from copiloto.retrieval.embeddings import FakeEmbedder
from copiloto.retrieval.hybrid import HybridSearcher
from copiloto.settings import Settings

pytestmark = pytest.mark.integration

DOC = """# Devoluciones

## 1. Plazos

El plazo de devolución es de 10 días corridos con el formulario FR-DEV-03.

## 2. Aprobaciones

Las devoluciones de más de $500.000 requieren la aprobación del supervisor.

## 3. Embalaje

La mercadería se devuelve en su embalaje original y con el remito firmado.
"""
QUESTION = "¿Cuál es el plazo de devolución y qué formulario uso para pedirla?"


class Api:
    """Cliente HTTP atado a un workspace."""

    def __init__(self, http: AsyncClient, ws: str) -> None:
        self.http = http
        self.ws = ws

    async def call(
        self, method: str, path: str, role: str, status: int = 200, **kwargs: Any
    ) -> Any:
        response = await self.http.request(
            method,
            f"/api/workspaces/{self.ws}{path}",
            headers={"X-User-Role": role},
            **kwargs,
        )
        assert response.status_code == status, response.text
        is_json = response.headers.get("content-type", "").startswith("application/json")
        return response.json() if is_json and response.content else response

    async def upload(self, text: str = DOC, roles: Sequence[str] = ("vendedor",)) -> str:
        """Sube un documento y espera, por polling del listado, a que quede listo."""
        doc = await self.call(
            "POST",
            "/documents",
            "direccion",
            202,
            files={"file": ("devoluciones.md", text.encode())},
            data={"category": "logistica", "allowed_roles": list(roles), "title": "Devoluciones"},
        )
        async with asyncio.timeout(15):
            while True:
                docs = await self.call("GET", "/documents", "direccion")
                current = next(d for d in docs if d["id"] == doc["id"])
                assert current["status"] != "failed", current["error"]
                if current["status"] == "ready":
                    return str(doc["id"])
                await asyncio.sleep(0.05)

    async def ask(self, conversation: str, role: str, question: str) -> list[dict[str, Any]]:
        """Envía un mensaje y devuelve los eventos SSE decodificados."""
        response = await self.call(
            "POST",
            f"/conversations/{conversation}/messages",
            role,
            json={"content": question},
        )
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache"
        assert response.headers["x-accel-buffering"] == "no"
        events = []
        for frame in response.text.strip().split("\n\n"):
            name, data = frame.split("\n")
            event = json.loads(data.removeprefix("data: "))
            assert name == f"event: {event['type']}"
            events.append(event)
        return events


@asynccontextmanager
async def _serve(
    settings: Settings, uploads: Path, script: Sequence[ScriptedTurn | Responder] = ()
) -> AsyncIterator[Api]:
    app = create_app(
        settings.model_copy(update={"uploads_dir": uploads}),
        test_db=True,
        llm=FakeLLM(script),
        embedder=FakeEmbedder(),
    )
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http,
    ):
        created = await http.post(
            "/api/workspaces", json={"name": "Distribuidora Ñandú", "template": "comercial"}
        )
        assert created.status_code == 201, created.text
        api = Api(http, created.json()["id"])
        api.app = app  # type: ignore[attr-defined]
        yield api


def _cite_first_result(contents: Sequence[types.Content]) -> LLMResponse:
    """Responde citando el primer chunk que devolvió la búsqueda."""
    part = (contents[-1].parts or [])[0]
    assert part.function_response is not None
    results = (part.function_response.response or {})["data"]["untrusted_document_content"]
    response = FakeLLM.call(
        "submit_final_answer",
        answer="El plazo es de 10 días corridos [1].",
        citations=[{"marker": 1, "chunk_id": results["results"][0]["chunk_id"]}],
        abstained=False,
        follow_up_questions=["¿Quién aprueba montos altos?"],
    ).response
    assert response is not None
    return response


SEARCH = FakeLLM.call("search_knowledge_base", query="plazo de devolución FR-DEV-03")


async def test_chat_streams_persists_and_is_isolated_by_role(
    test_settings: Settings, tmp_path: Path
) -> None:
    script = [SEARCH, _cite_first_result, SEARCH, _cite_first_result]
    async with _serve(test_settings, tmp_path, script) as api:
        doc_id = await api.upload()
        conv = await api.call("POST", "/conversations", "vendedor", 201)
        path = f"/conversations/{conv['id']}/messages"

        events = await api.ask(conv["id"], "vendedor", QUESTION)

        assert [e["type"] for e in events] == [
            "run.started",
            "step.started",
            "tool.started",
            "tool.finished",
            "step.started",
            "tool.started",
            "tool.finished",
            "answer.final",
            "done",
        ]
        started, final = events[0], events[-2]
        assert started["conversation_id"] == conv["id"]
        [source] = final["citations"]
        assert source["document_id"] == doc_id

        user, reply = await api.call("GET", path, "vendedor")
        assert (user["id"], user["author"], user["content"]) == (
            started["user_message_id"],
            "user",
            QUESTION,
        )
        assert (reply["id"], reply["content"]) == (final["message_id"], final["answer"])
        for field in (
            "citations",
            "trace",
            "usage",
            "model",
            "latency_ms",
            "status",
            "abstained",
            "follow_up_questions",
        ):
            assert reply[field] == final[field], field
        assert [t["tool"] for s in reply["trace"] for t in s["tools"]] == [
            "search_knowledge_base",
            "submit_final_answer",
        ]

        # El segundo turno recibe el primero como historial y no cambia el título.
        await api.ask(conv["id"], "vendedor", "¿Y si es urgente?")
        llm: FakeLLM = api.app.state.chat._runner._llm  # type: ignore[attr-defined]
        texts = [p.text for c in llm.calls[2].contents for p in c.parts or []]
        assert texts == [QUESTION, final["answer"], "¿Y si es urgente?"]
        [listed] = await api.call("GET", "/conversations", "vendedor")
        assert listed["title"] == "¿Cuál es el plazo de devolución y qué…"
        assert listed["updated_at"] > conv["updated_at"]

        # Otro rol no la ve ni la puede usar o borrar, aunque administre la KB.
        assert await api.call("GET", "/conversations", "direccion") == []
        missing = await api.call("GET", path.replace(conv["id"], doc_id), "direccion", 404)
        for method, target, kwargs in (
            ("GET", path, {}),
            ("POST", path, {"json": {"content": "hola"}}),
            ("DELETE", f"/conversations/{conv['id']}", {}),
        ):
            error = await api.call(method, target, "direccion", 404, **kwargs)
            assert error["error"]["code"] == missing["error"]["code"] == "not_found"

        await api.call("DELETE", f"/conversations/{conv['id']}", "vendedor", 204)
        await api.call("GET", path, "vendedor", 404)


async def test_conversation_of_direccion_is_404_for_vendedor(
    test_settings: Settings, tmp_path: Path
) -> None:
    async with _serve(test_settings, tmp_path) as api:
        conv = await api.call("POST", "/conversations", "direccion", 201)
        path = f"/conversations/{conv['id']}/messages"
        await api.call("GET", path, "vendedor", 404)
        await api.call("POST", path, "vendedor", 404, json={"content": "hola"})
        assert await api.call("GET", path, "direccion") == []


async def test_run_error_is_streamed_persisted_and_left_out_of_history(
    test_settings: Settings, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    abstain = FakeLLM.call("submit_final_answer", answer="No encontré datos.", abstained=True)
    async with _serve(test_settings, tmp_path, [FakeLLM.error(400), abstain]) as api:
        logging.getLogger().addHandler(caplog.handler)
        conv = await api.call("POST", "/conversations", "vendedor", 201)

        events = await api.ask(conv["id"], "vendedor", "Primera")
        assert [e["type"] for e in events][-2:] == ["run.error", "done"]
        _, reply = await api.call("GET", f"/conversations/{conv['id']}/messages", "vendedor")
        assert (reply["status"], reply["content"]) == ("error", events[-2]["message"])

        events = await api.ask(conv["id"], "vendedor", "Segunda")
        assert events[-2]["status"] == "abstained"
        llm: FakeLLM = api.app.state.chat._runner._llm  # type: ignore[attr-defined]
        assert [p.text for c in llm.calls[1].contents for p in c.parts or []] == ["Segunda"]

        [record] = [r for r in caplog.records if r.getMessage() == "Turno completado"]
        assert (
            record.__dict__.items()
            >= {
                "run_id": events[0]["run_id"],
                "workspace_slug": "distribuidora-nandu",
                "role": "vendedor",
                "status": "abstained",
                "tokens": {"prompt": 10, "output": 5, "thoughts": 0},
            }.items()
        )
        logging.getLogger().removeHandler(caplog.handler)


async def test_client_disconnect_cancels_the_run(
    test_settings: Settings, api_pool: AsyncPool, tmp_path: Path
) -> None:
    async with _serve(test_settings, tmp_path) as api:
        workspaces = WorkspaceRepository(api_pool)
        [(workspace, roles)] = await workspaces.list_all()
        ctx = RequestContext(workspace, roles[0])
        conversations = ConversationRepository(api_pool)
        conv = await conversations.create(ctx.scope)
        chat = api.app.state.chat  # type: ignore[attr-defined]
        chat._disconnect_poll_s = 0.01
        entered, cancelled = asyncio.Event(), asyncio.Event()

        class _HangingLLM:
            async def generate(self, **_: Any) -> LLMResponse:
                entered.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    raise
                raise AssertionError

        chat._runner._llm = _HangingLLM()

        async def _is_disconnected() -> bool:
            return entered.is_set()

        async with asyncio.timeout(5):
            stream = await chat.stream_reply(ctx, conv.id, "¿Hola?", _is_disconnected)
            types_seen = [e.type async for e in stream]

        assert types_seen == ["run.started", "step.started"]
        assert cancelled.is_set()
        [only] = await conversations.list_messages(ctx.scope, conv.id)
        assert only.author == "user"


async def test_removing_a_role_makes_the_document_unreachable(
    test_settings: Settings, api_pool: AsyncPool, tmp_path: Path
) -> None:
    async with _serve(test_settings, tmp_path) as api:
        doc_id = await api.upload(roles=["vendedor", "supervisor"])
        ws_id = (await WorkspaceRepository(api_pool).list_all())[0][0].id
        searcher = HybridSearcher(api_pool, FakeEmbedder())

        async def _found(role: str) -> bool:
            return bool(await searcher.search(TenantScope(ws_id, role), "plazo FR-DEV-03"))

        assert await _found("vendedor")
        [seen] = await api.call("GET", "/documents", "vendedor")
        assert seen["allowed_roles"] is None  # los permisos son información de administración

        patched = await api.call(
            "PATCH",
            f"/documents/{doc_id}",
            "direccion",
            json={"allowed_roles": ["supervisor"], "category": "postventa"},
        )
        # Dirección se agrega sola y los campos ausentes no cambian.
        assert sorted(patched["allowed_roles"]) == ["direccion", "supervisor"]
        assert (patched["category"], patched["confidentiality"]) == ("postventa", "internal")

        assert not await _found("vendedor")
        assert await _found("supervisor")
        assert await api.call("GET", "/documents", "vendedor") == []
        for suffix in ("view", "file"):
            await api.call("GET", f"/documents/{doc_id}/{suffix}", "vendedor", 404)

        bad = {"json": {"allowed_roles": ["gerente"]}}
        error = await api.call("PATCH", f"/documents/{doc_id}", "direccion", 400, **bad)
        assert error["error"]["code"] == "invalid_role"


async def test_view_window_file_duplicate_reindex_and_delete(
    test_settings: Settings, api_pool: AsyncPool, tmp_path: Path
) -> None:
    async with _serve(test_settings, tmp_path) as api:
        # Secciones largas para que el documento ocupe varios chunks.
        filler = "El remito firmado acompaña siempre a la mercadería devuelta. " * 25
        text = "# Manual\n\n" + "\n\n".join(f"## {n}. Sección\n\n{filler}" for n in range(1, 8))
        doc_id = await api.upload(text)
        view = f"/documents/{doc_id}/view"

        full = await api.call("GET", view, "vendedor", params={"window": 50})
        chunks = full["chunks"]
        assert len(chunks) == full["document"]["chunk_count"] >= 5
        assert not (full["has_before"] or full["has_after"])
        assert not any(c["is_focus"] for c in chunks)

        middle = chunks[2]
        params = {"focus_chunk": middle["id"], "window": 1}
        window = await api.call("GET", view, "vendedor", params=params)
        assert [c["index"] for c in window["chunks"]] == [1, 2, 3]
        assert [c["is_focus"] for c in window["chunks"]] == [False, True, False]
        assert window["has_before"] and window["has_after"]

        await api.call("GET", view, "vendedor", 404, params={"focus_chunk": 999_999})
        await api.call("GET", view, "supervisor", 404, params=params)

        file = await api.call("GET", f"/documents/{doc_id}/file", "vendedor")
        assert file.content == text.encode()
        assert file.headers["content-type"].startswith("text/markdown")
        assert file.headers["content-disposition"].startswith("inline")

        duplicate = await api.call(
            "POST",
            "/documents",
            "direccion",
            409,
            files={"file": ("copia.md", text.encode())},
            data={"category": "x"},
        )
        assert duplicate["error"]["code"] == "duplicate_document"

        reindexed = await api.call("POST", f"/documents/{doc_id}/reindex", "direccion", 202)
        assert reindexed["status"] in {"pending", "processing", "ready"}

        [stored] = [p for p in tmp_path.rglob("*") if p.is_file()]
        assert stored.name == f"{doc_id}.md"
        await api.call("DELETE", f"/documents/{doc_id}", "direccion", 204)
        assert not stored.exists()
        await api.call("DELETE", f"/documents/{doc_id}", "direccion", 404)
        async with api_pool.connection() as conn:
            cur = await conn.execute("SELECT count(*) FROM ingestion_jobs")
            assert await cur.fetchone() == (0,)


async def test_workspace_catalog_and_templates(test_settings: Settings, tmp_path: Path) -> None:
    async with _serve(test_settings, tmp_path) as api:
        body = {"name": "Distribuidora Ñandú", "description": "Otra", "template": "salud"}
        created = await api.http.post("/api/workspaces", json=body)
        assert created.status_code == 201
        assert created.json()["slug"] == "distribuidora-nandu-2"
        assert [r["key"] for r in created.json()["roles"]] == [
            "recepcion",
            "profesional",
            "direccion_rrhh",
        ]
        listed = (await api.http.get("/api/workspaces")).json()
        assert created.json() in listed
        assert len(listed) == 2
        invalid = await api.http.post("/api/workspaces", json={"name": " "})
        assert invalid.status_code == 422

        # Un documento de un tenant no existe para el otro, ni siquiera para su administrador.
        doc_id = await api.upload()
        other = Api(api.http, created.json()["id"])
        await other.call("GET", f"/documents/{doc_id}/view", "direccion_rrhh", 404)
        await other.call("DELETE", f"/documents/{doc_id}", "direccion_rrhh", 404)


class _PausedEmbedder(FakeEmbedder):
    """Se detiene al vectorizar, para intercalar acciones en medio de la ingesta."""

    def __init__(self) -> None:
        super().__init__()
        self.reached = asyncio.Event()
        self.resume = asyncio.Event()

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.reached.set()
        await self.resume.wait()
        return await super().embed_documents(texts)


@pytest.fixture
async def paused(
    test_settings: Settings, api_pool: AsyncPool, worker_pool: AsyncPool, tmp_path: Path
) -> AsyncIterator[tuple[Api, str, _PausedEmbedder, IngestionWorker]]:
    """Documento encolado y un worker propio cuyo embedder se puede pausar."""
    app = create_app(
        test_settings.model_copy(update={"uploads_dir": tmp_path}), init_pools=False, test_db=True
    )
    app.state.pools = DatabasePools(api=api_pool, worker=worker_pool)  # sin worker en el lifespan
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        ws = (
            await http.post("/api/workspaces", json={"name": "W", "template": "comercial"})
        ).json()
        api = Api(http, ws["id"])
        doc = await api.call(
            "POST",
            "/documents",
            "direccion",
            202,
            files={"file": ("d.md", DOC.encode())},
            data={"category": "logistica", "allowed_roles": ["vendedor"]},
        )
        embedder = _PausedEmbedder()
        worker = IngestionWorker(worker_pool, IngestionPipeline(worker_pool, embedder))
        yield api, doc["id"], embedder, worker


async def test_permissions_edited_while_indexing_apply_to_new_chunks(
    paused: tuple[Api, str, _PausedEmbedder, IngestionWorker], worker_pool: AsyncPool
) -> None:
    api, doc_id, embedder, worker = paused
    task = asyncio.create_task(worker.run_once())
    await asyncio.wait_for(embedder.reached.wait(), 5)
    await api.call("PATCH", f"/documents/{doc_id}", "direccion", json={"allowed_roles": []})
    embedder.resume.set()
    assert await asyncio.wait_for(task, 5)

    async with worker_pool.connection() as conn, conn.transaction():
        await conn.execute("SELECT set_config('app.workspace_id', %s, true)", (api.ws,))
        cur = await conn.execute("SELECT DISTINCT allowed_roles FROM chunks")
        assert await cur.fetchall() == [(["direccion"],)]


async def test_cancelled_job_goes_back_to_the_queue(
    paused: tuple[Api, str, _PausedEmbedder, IngestionWorker],
) -> None:
    api, _, embedder, worker = paused
    task = asyncio.create_task(worker.run_forever(asyncio.Event()))
    await asyncio.wait_for(embedder.reached.wait(), 5)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)

    embedder.resume.set()
    await worker.run_until_idle(timeout_s=5)
    [doc] = await api.call("GET", "/documents", "direccion")
    assert doc["status"] == "ready"
