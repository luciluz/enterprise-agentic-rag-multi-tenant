"""Jerarquía de errores del dominio de Copiloto Interno."""

from __future__ import annotations


class CopilotoError(Exception):
    """Error base del dominio."""


class MigrationError(CopilotoError):
    """Error al ejecutar o verificar migraciones SQL."""


class MigrationChecksumError(MigrationError):
    """El checksum de una migración ya aplicada difiere del archivo actual."""
