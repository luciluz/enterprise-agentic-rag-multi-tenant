"""Construcción del índice jerárquico (outline) y resumen determinista de documentos."""

from __future__ import annotations

from copiloto.domain.models import OutlineItem
from copiloto.ingestion.blocks import BlockType, ParsedDocument


def build_outline(doc: ParsedDocument) -> list[OutlineItem]:
    """Extrae los títulos de sección del documento preservando nivel y página."""
    items: list[OutlineItem] = []
    for block in doc.blocks:
        if block.type == BlockType.HEADING and block.text.strip():
            items.append(
                OutlineItem(
                    level=block.level or 1,
                    title=block.text.strip(),
                    page=block.page,
                )
            )
    return items


def _truncate_clean(text: str, max_chars: int) -> str:
    """Recorta texto sin partir palabras a la mitad, agregando elipsis si corresponde."""
    clean = " ".join(text.split())
    if len(clean) <= max_chars:
        return clean
    if max_chars <= 1:
        return clean[:max_chars]

    cut = clean[: max_chars - 1].rsplit(" ", 1)[0]
    if not cut:
        cut = clean[: max_chars - 1]
    return f"{cut}…"


def deterministic_summary(doc: ParsedDocument, max_chars: int = 300) -> str:
    """Genera un resumen determinista priorizando front-matter y primeros párrafos."""
    meta_summary = doc.metadata.get("summary")
    if isinstance(meta_summary, str) and meta_summary.strip():
        return _truncate_clean(meta_summary, max_chars)

    prose_parts: list[str] = []
    current_len = 0
    for block in doc.blocks:
        if block.type in (BlockType.PARAGRAPH, BlockType.LIST_ITEM):
            prose_parts.append(block.text)
            current_len += len(block.text) + 1
            if current_len >= max_chars:
                break

    if not prose_parts:
        for block in doc.blocks:
            if block.type == BlockType.HEADING:
                prose_parts.append(block.text)
                current_len += len(block.text) + 3
                if current_len >= max_chars:
                    break

    if not prose_parts:
        return ""

    return _truncate_clean(" ".join(prose_parts), max_chars)
