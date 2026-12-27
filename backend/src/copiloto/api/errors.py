"""Traducción de errores al formato `{"error": {"code", "message"}}` de la API."""

from __future__ import annotations

import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from copiloto.domain.errors import (
    ChatUnavailableError,
    ConversationNotFoundError,
    CopilotoError,
    DocumentNotFoundError,
    DuplicateDocumentError,
    DuplicateWorkspaceError,
    InvalidRoleError,
    PayloadTooLargeError,
    PermissionDeniedError,
    UnsupportedMediaTypeError,
    WorkspaceNotFoundError,
)

logger = logging.getLogger(__name__)

# Un error de dominio que no figura acá es una falla interna: responde 500 sin su mensaje.
_DOMAIN_ERRORS: dict[type[CopilotoError], tuple[int, str]] = {
    InvalidRoleError: (400, "invalid_role"),
    PermissionDeniedError: (403, "forbidden"),
    WorkspaceNotFoundError: (404, "workspace_not_found"),
    DocumentNotFoundError: (404, "not_found"),
    ConversationNotFoundError: (404, "not_found"),
    DuplicateDocumentError: (409, "duplicate_document"),
    DuplicateWorkspaceError: (409, "duplicate_workspace"),
    PayloadTooLargeError: (413, "payload_too_large"),
    UnsupportedMediaTypeError: (415, "unsupported_media_type"),
    ChatUnavailableError: (503, "chat_unavailable"),
}


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


async def _on_domain_error(request: Request, exc: Exception) -> JSONResponse:
    for cls in type(exc).__mro__:
        if cls in _DOMAIN_ERRORS:
            status, code = _DOMAIN_ERRORS[cls]
            return _error(status, code, str(exc))
    return await _on_unexpected_error(request, exc)


async def _on_validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    details = "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
    )
    return _error(422, "validation_error", f"Solicitud inválida: {details}")


async def _on_http_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, HTTPException)
    response = _error(exc.status_code, HTTPStatus(exc.status_code).name.lower(), str(exc.detail))
    response.headers.update(exc.headers or {})
    return response


async def _on_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Error no controlado en %s %s", request.method, request.url.path, exc_info=exc)
    return _error(500, "internal_error", "Ocurrió un error inesperado.")


def register_error_handlers(app: FastAPI) -> None:
    """Instala los handlers en la aplicación."""
    app.add_exception_handler(CopilotoError, _on_domain_error)
    app.add_exception_handler(RequestValidationError, _on_validation_error)
    app.add_exception_handler(HTTPException, _on_http_error)
    app.add_exception_handler(Exception, _on_unexpected_error)
