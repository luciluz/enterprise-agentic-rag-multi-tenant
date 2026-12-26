"""Parser de texto plano (.txt) con detección de títulos en MAYÚSCULAS o numerados y párrafos."""

from __future__ import annotations

import re
from typing import ClassVar

from copiloto.ingestion.blocks import Block, BlockType, ParsedDocument

_NUMBERED_LINE_RE = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+\S+")
_BULLET_LINE_RE = re.compile(r"^(?:[-•*])\s+(.*)$")


def _decode_text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _detect_txt_heading_level(line: str) -> int | None:
    """Detecta títulos en MAYÚSCULAS o secciones numeradas cortas."""
    clean = line.strip()
    if not clean or len(clean) > 120:
        return None

    m = _NUMBERED_LINE_RE.match(clean)
    if m and not clean.endswith("."):
        depth = len(m.group(1).split("."))
        return min(6, max(1, depth))

    letters = [ch for ch in clean if ch.isalpha()]
    if len(letters) >= 3 and clean == clean.upper() and not clean.endswith("."):
        return 1

    return None


class TextParser:
    """Extrae bloques de archivos TXT separando títulos, listas y párrafos por línea en blanco."""

    mime_types: ClassVar[frozenset[str]] = frozenset({"text/plain"})

    def parse(self, data: bytes, filename: str) -> ParsedDocument:
        """Convierte texto plano en bloques estructurados sin páginas (page=None)."""
        raw = _decode_text(data).replace("\r\n", "\n").replace("\r", "\n")
        blocks: list[Block] = []
        para_buffer: list[str] = []

        def flush_paragraph() -> None:
            nonlocal para_buffer
            if para_buffer:
                blocks.append(
                    Block(type=BlockType.PARAGRAPH, text="\n".join(para_buffer), page=None)
                )
                para_buffer = []

        for raw_line in raw.split("\n"):
            stripped = raw_line.strip()
            if not stripped:
                flush_paragraph()
                continue

            heading_lvl = _detect_txt_heading_level(stripped)
            if heading_lvl is not None and not para_buffer:
                blocks.append(
                    Block(type=BlockType.HEADING, text=stripped, page=None, level=heading_lvl)
                )
                continue

            bullet_match = _BULLET_LINE_RE.match(stripped)
            if bullet_match:
                flush_paragraph()
                blocks.append(
                    Block(type=BlockType.LIST_ITEM, text=bullet_match.group(1).strip(), page=None)
                )
                continue

            para_buffer.append(stripped)

        flush_paragraph()
        return ParsedDocument(blocks=blocks, page_count=None, metadata={})
