"""Registro y detectores de parsers por formato (PDF, DOCX, Markdown y texto plano)."""

from copiloto.ingestion.parsers.base import Parser, detect_mime_type, get_parser

__all__ = ["Parser", "detect_mime_type", "get_parser"]
