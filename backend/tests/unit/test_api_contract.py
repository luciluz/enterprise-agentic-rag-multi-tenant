"""Contrato HTTP sin DB: identidad, permisos, validación de uploads y formato de error (§6)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient, Response

from copiloto.api.app import create_app
from copiloto.api.deps import get_api_pool, get_document_service, get_workspace_repo
from copiloto.domain.models import RoleRecord, WorkspaceRecord
from copiloto.services.documents import DocumentService
from copiloto.settings import Settings

WS = UUID("00000000-0000-0000-0000-00000000000a")
DOCS = f"/api/workspaces/{WS}/documents"
ADMIN = {"X-User-Role": "direccion"}
SELLER = {"X-User-Role": "vendedor"}


class _FakeWorkspaces:
    async def get_by_id(self, workspace_id: UUID) -> WorkspaceRecord | None:
        if workspace_id != WS:
            return None
        return WorkspaceRecord(WS, "demo", "Demo", "", "general", "#6366f1", True)

    async def list_roles(self, workspace_id: UUID) -> list[RoleRecord]:
        return [
            RoleRecord(WS, "vendedor", "Vendedor", 1, False, "#0ea5e9"),
            RoleRecord(WS, "direccion", "Dirección", 2, True, "#8b5cf6"),
        ]


class _NoDatabase:
    """Falla si algún caso llega a la DB: todos deben resolverse antes."""

    def connection(self) -> Any:
        raise RuntimeError("detalle interno de la DB")


@pytest.fixture
async def client(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    app = create_app(Settings(_env_file=None), init_pools=False)
    pool: Any = _NoDatabase()
    app.dependency_overrides[get_api_pool] = lambda: pool
    app.dependency_overrides[get_workspace_repo] = _FakeWorkspaces
    app.dependency_overrides[get_document_service] = lambda: DocumentService(
        pool, uploads_dir=tmp_path, max_upload_mb=1
    )
    # Con raise_app_exceptions=False se ve la respuesta 500 tal como la recibe un cliente real.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


def _assert_error(response: Response, status: int, code: str) -> str:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == code
    message: str = body["error"]["message"]
    assert message
    return message


async def _upload(
    client: AsyncClient, name: str, data: bytes, headers: dict[str, str], **form: Any
) -> Response:
    return await client.post(
        DOCS,
        headers=headers,
        files={"file": (name, data)},
        data={"category": "comercial", "allowed_roles": ["vendedor"], **form},
    )


async def test_unknown_role_is_400(client: AsyncClient) -> None:
    _assert_error(await client.get(DOCS, headers={"X-User-Role": "ceo"}), 400, "invalid_role")


async def test_unknown_workspace_is_404(client: AsyncClient) -> None:
    response = await client.get(f"/api/workspaces/{uuid4()}/documents", headers=ADMIN)
    _assert_error(response, 404, "workspace_not_found")


async def test_missing_role_header_is_422(client: AsyncClient) -> None:
    assert "X-User-Role" in _assert_error(await client.get(DOCS), 422, "validation_error")


async def test_kb_operations_require_can_manage_kb(client: AsyncClient) -> None:
    doc = f"{DOCS}/{uuid4()}"
    responses = [
        await _upload(client, "a.md", b"# Hola", SELLER),
        await client.patch(doc, headers=SELLER, json={"category": "rrhh"}),
        await client.delete(doc, headers=SELLER),
        await client.post(f"{doc}/reindex", headers=SELLER),
    ]
    for response in responses:
        _assert_error(response, 403, "forbidden")


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("foto.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32),
        ("disfrazado.pdf", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32),
        ("binario.txt", b"MZ\x00\x01\x02"),
        ("planilla.csv", b"a,b,c"),
    ],
)
async def test_unsupported_type_is_415(client: AsyncClient, name: str, data: bytes) -> None:
    _assert_error(await _upload(client, name, data, ADMIN), 415, "unsupported_media_type")


async def test_oversized_file_is_413(client: AsyncClient, tmp_path: Path) -> None:
    response = await _upload(client, "grande.txt", b"a" * (1024 * 1024 + 1), ADMIN)
    _assert_error(response, 413, "payload_too_large")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("form", [{"category": "  "}, {"confidentiality": "secreto"}])
async def test_invalid_upload_metadata_is_422(client: AsyncClient, form: dict[str, str]) -> None:
    _assert_error(await _upload(client, "a.md", b"# Hola", ADMIN, **form), 422, "validation_error")


@pytest.mark.parametrize("body", [{}, {"allowed_roles": None}, {"title": "no editable"}])
async def test_invalid_patch_is_422(client: AsyncClient, body: dict[str, Any]) -> None:
    response = await client.patch(f"{DOCS}/{uuid4()}", headers=ADMIN, json=body)
    _assert_error(response, 422, "validation_error")


async def test_chat_without_api_key_is_503(client: AsyncClient) -> None:
    url = f"/api/workspaces/{WS}/conversations/{uuid4()}/messages"
    response = await client.post(url, headers=SELLER, json={"content": "Hola"})
    assert "GEMINI_API_KEY" in _assert_error(response, 503, "chat_unavailable")


async def test_framework_errors_use_the_same_format(client: AsyncClient) -> None:
    _assert_error(await client.get("/api/no-existe"), 404, "not_found")
    wrong_method = await client.put("/api/workspaces")
    _assert_error(wrong_method, 405, "method_not_allowed")
    assert "GET" in wrong_method.headers["allow"]


async def test_unexpected_error_hides_details(client: AsyncClient) -> None:
    message = _assert_error(await client.get(DOCS, headers=ADMIN), 500, "internal_error")
    assert "DB" not in message
