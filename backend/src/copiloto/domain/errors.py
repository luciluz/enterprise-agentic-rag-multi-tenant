"""Jerarquía de errores del dominio de Copiloto Interno."""

from __future__ import annotations


class CopilotoError(Exception):
    """Error base del dominio."""


class MigrationError(CopilotoError):
    """Error al ejecutar o verificar migraciones SQL."""


class MigrationChecksumError(MigrationError):
    """El checksum de una migración ya aplicada difiere del archivo actual."""


class WorkspaceNotFoundError(CopilotoError):
    """El workspace solicitado no existe."""


class DuplicateWorkspaceError(CopilotoError):
    """Ya existe un workspace con el mismo slug."""


class SeedError(CopilotoError):
    """Los archivos de seed son inválidos o la carga no terminó correctamente."""


class EvalConfigError(CopilotoError):
    """Los casos de evaluación son inválidos o no coinciden con los datos cargados."""


class InvalidRoleError(CopilotoError):
    """Uno o más roles no existen dentro del workspace indicado."""


class DocumentNotFoundError(CopilotoError):
    """El documento solicitado no existe o no es visible en el scope actual."""


class DuplicateDocumentError(CopilotoError):
    """Ya existe un documento con el mismo hash SHA-256 en el workspace."""


class UnsupportedMediaTypeError(CopilotoError):
    """El tipo MIME o formato del archivo no está soportado para ingesta."""


class PayloadTooLargeError(CopilotoError):
    """El archivo supera el límite de tamaño configurado."""


class DocumentParseError(CopilotoError):
    """Fallo al extraer bloques estructurados del archivo fuente."""


class PermissionDeniedError(CopilotoError):
    """El rol no puede administrar la base de conocimiento."""


class ConversationNotFoundError(CopilotoError):
    """La conversación no existe o no pertenece al rol actual."""


class ChatUnavailableError(CopilotoError):
    """El chat no está configurado (falta la clave de Gemini)."""
