"""Parser de DOCX recorriendo párrafos y tablas en orden real del cuerpo XML."""

from __future__ import annotations

import io
import re
from typing import ClassVar

import docx
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

from copiloto.domain.errors import DocumentParseError
from copiloto.ingestion.blocks import Block, BlockType, ParsedDocument, format_markdown_table

_HEADING_STYLE_RE = re.compile(r"^(?:heading|t[íi]tulo)\s*(\d+)$", re.IGNORECASE)
_BULLET_PREFIX_RE = re.compile(r"^(?:[-•*▪◦])\s+(.*)$")


def _heading_level_from_style(style_name: str) -> int | None:
    clean = style_name.strip()
    if clean.lower() in {"title", "título", "titulo"}:
        return 1
    match = _HEADING_STYLE_RE.match(clean)
    if match:
        return min(6, max(1, int(match.group(1))))
    return None


def _is_list_paragraph(para: Paragraph, style_name: str) -> bool:
    lowered = style_name.lower()
    if any(token in lowered for token in ("list", "lista", "viñeta", "bullet")):
        return True
    p_pr = para._p.pPr
    return bool(p_pr is not None and p_pr.numPr is not None)


class DocxParser:
    """Extrae bloques de archivos DOCX respetando estilos Heading/Título, listas y tablas."""

    mime_types: ClassVar[frozenset[str]] = frozenset(
        {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
    )

    def parse(self, data: bytes, filename: str) -> ParsedDocument:
        """Recorre document.element.body en orden exacto; DOCX no tiene páginas (page=None)."""
        try:
            document = docx.Document(io.BytesIO(data))
        except Exception as exc:
            raise DocumentParseError(f"No se pudo abrir el DOCX '{filename}': {exc}") from exc

        blocks: list[Block] = []
        for child in document.element.body.iterchildren():
            if isinstance(child, CT_P):
                para = Paragraph(child, document)
                text = para.text.strip()
                if not text:
                    continue

                style_name = para.style.name if para.style and para.style.name else ""
                heading_lvl = _heading_level_from_style(style_name)
                if heading_lvl is not None:
                    blocks.append(
                        Block(type=BlockType.HEADING, text=text, page=None, level=heading_lvl)
                    )
                    continue

                bullet_match = _BULLET_PREFIX_RE.match(text)
                if _is_list_paragraph(para, style_name):
                    item_text = bullet_match.group(1).strip() if bullet_match else text
                    blocks.append(Block(type=BlockType.LIST_ITEM, text=item_text, page=None))
                elif bullet_match:
                    blocks.append(
                        Block(
                            type=BlockType.LIST_ITEM,
                            text=bullet_match.group(1).strip(),
                            page=None,
                        )
                    )
                else:
                    blocks.append(Block(type=BlockType.PARAGRAPH, text=text, page=None))

            elif isinstance(child, CT_Tbl):
                table = Table(child, document)
                rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
                md_table = format_markdown_table(rows)
                if md_table:
                    blocks.append(Block(type=BlockType.TABLE, text=md_table, page=None))

        return ParsedDocument(blocks=blocks, page_count=None, metadata={})
