"""Estructuras intermedias normalizadas que producen los parsers de documentos."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class BlockType(StrEnum):
    """Tipos de bloque estructural reconocidos en un documento."""

    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST_ITEM = "list_item"
    TABLE = "table"


@dataclass(frozen=True, slots=True)
class Block:
    """Unidad estructural extraída de un documento con trazabilidad de página."""

    type: BlockType
    text: str  # en TABLE contiene la tabla serializada en Markdown GFM
    page: int | None
    level: int | None = None  # nivel jerárquico (1..6) cuando type == HEADING


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    """Resultado crudo de parsear un archivo antes de normalización y chunking."""

    blocks: list[Block]
    page_count: int | None
    metadata: dict[str, Any] = field(default_factory=dict)


def clean_cell_text(value: str | None) -> str:
    """Limpia el texto de una celda para que sea válido en una fila de tabla Markdown."""
    if not value:
        return ""
    collapsed = " ".join(value.replace("\u00a0", " ").split())
    return collapsed.replace("|", r"\|")


def format_markdown_table(rows: Sequence[Sequence[str | None]]) -> str:
    """Convierte una matriz de filas/celdas en una tabla Markdown GFM bien formada."""
    cleaned_rows: list[list[str]] = []
    max_cols = 0

    for row in rows:
        cells = [clean_cell_text(cell) for cell in row]
        if any(cells):
            cleaned_rows.append(cells)
            max_cols = max(max_cols, len(cells))

    if not cleaned_rows or max_cols == 0:
        return ""

    padded = [r + [""] * (max_cols - len(r)) for r in cleaned_rows]
    header = padded[0]
    separator = ["---"] * max_cols
    body = padded[1:]

    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(separator) + " |",
    ]
    for data_row in body:
        lines.append("| " + " | ".join(data_row) + " |")
    return "\n".join(lines)
