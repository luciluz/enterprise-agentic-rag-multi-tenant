"""Protocolo común de parsers, detección real de MIME y registro por tipo."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import ClassVar, Protocol

import filetype

from copiloto.domain.errors import UnsupportedMediaTypeError
from copiloto.ingestion.blocks import ParsedDocument

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_MIME = "application/pdf"
MARKDOWN_MIME = "text/markdown"
TEXT_MIME = "text/plain"

ALLOWED_MIMES = frozenset({PDF_MIME, DOCX_MIME, MARKDOWN_MIME, TEXT_MIME})


class Parser(Protocol):
    """Contrato para transformar bytes de un archivo en bloques estructurados."""

    mime_types: ClassVar[frozenset[str]]

    def parse(self, data: bytes, filename: str) -> ParsedDocument: ...


def _is_docx_zip(data: bytes) -> bool:
    """Verifica si un contenedor ZIP corresponde a un documento Word OpenXML (.docx)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            return "word/document.xml" in set(zf.namelist())
    except zipfile.BadZipFile:
        return False


def _looks_like_text(data: bytes) -> bool:
    """Descarta binarios arbitrarios verificando ausencia de bytes NUL."""
    if b"\x00" in data[:8192]:
        return False
    try:
        data[:8192].decode("utf-8")
        return True
    except UnicodeDecodeError:
        try:
            data[:8192].decode("latin-1")
            return True
        except UnicodeDecodeError:
            return False


def detect_mime_type(data: bytes, filename: str) -> str:
    """Detecta el MIME real con filetype y cae a extensión verificada para MD/TXT."""
    guessed = filetype.guess(data)
    if guessed is not None:
        if guessed.mime == PDF_MIME:
            return PDF_MIME
        if guessed.mime == DOCX_MIME or (guessed.mime == "application/zip" and _is_docx_zip(data)):
            return DOCX_MIME
        raise UnsupportedMediaTypeError(f"Tipo MIME no soportado: {guessed.mime}")

    if _is_docx_zip(data):
        return DOCX_MIME

    suffix = Path(filename).suffix.lower()
    if suffix in {".md", ".markdown"} and _looks_like_text(data):
        return MARKDOWN_MIME
    if suffix == ".txt" and _looks_like_text(data):
        return TEXT_MIME

    raise UnsupportedMediaTypeError(
        f"Formato de archivo no permitido para '{filename}'. Se admiten PDF, DOCX, MD y TXT."
    )


def get_parser(mime_type: str) -> Parser:
    """Devuelve la instancia del parser registrado para el MIME indicado."""
    from copiloto.ingestion.parsers.docx import DocxParser
    from copiloto.ingestion.parsers.markdown import MarkdownParser
    from copiloto.ingestion.parsers.pdf import PdfParser
    from copiloto.ingestion.parsers.text import TextParser

    parsers: tuple[Parser, ...] = (
        PdfParser(),
        DocxParser(),
        MarkdownParser(),
        TextParser(),
    )
    normalized = mime_type.split(";", 1)[0].strip().lower()
    for parser in parsers:
        if normalized in parser.mime_types:
            return parser

    raise UnsupportedMediaTypeError(f"No hay parser registrado para MIME '{mime_type}'")
