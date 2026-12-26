"""Jerarquía de errores para llamadas a modelos de lenguaje y embeddings."""

from __future__ import annotations

from copiloto.domain.errors import CopilotoError


class LLMError(CopilotoError):
    """Error base de comunicación o ejecución con el proveedor LLM."""


class LLMRateLimited(LLMError):
    """Límite de tasa temporal agotado tras agotar los reintentos configurados."""


class LLMQuotaExhausted(LLMError):
    """Cuota diaria del Free Tier agotada (no se debe reintentar en el turno)."""


class LLMUnavailable(LLMError):
    """El servicio del proveedor no está disponible tras agotar los reintentos."""


class LLMRequestError(LLMError):
    """Solicitud inválida o rechazada por permisos/configuración (400/403/404)."""
