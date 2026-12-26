"""Normalización de bloques: limpieza de encabezados/pies repetidos, guiones y espacios."""

from __future__ import annotations

import re
from collections import Counter

from copiloto.ingestion.blocks import Block, BlockType, ParsedDocument

_HYPHEN_BREAK_RE = re.compile(r"([A-Za-zÁÉÍÓÚÜÑáéíóúüñ])-\s*\n\s*([a-záéíóúüñ])")
_HORIZONTAL_SPACE_RE = re.compile(r"[ \t\u00a0\u200b]+")
_PAGE_NUMBER_LINE_RE = re.compile(
    r"^(?:p[áa]g(?:ina)?\.?\s*)?\d+(?:\s*(?:de|/)\s*\d+)?$",
    re.IGNORECASE,
)


def _normalize_prose_text(text: str) -> str:
    """Une palabras cortadas por guion de fin de línea y colapsa espacios redundantes."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _HYPHEN_BREAK_RE.sub(r"\1\2", cleaned)
    lines = [_HORIZONTAL_SPACE_RE.sub(" ", line).strip() for line in cleaned.split("\n")]
    non_empty = [line for line in lines if line]
    return " ".join(non_empty).strip()


def _header_footer_fingerprint(text: str) -> str:
    """Normaliza dígitos variables de numeración de página para detectar encabezados/pies fijos."""
    compact = _HORIZONTAL_SPACE_RE.sub(" ", text).strip().lower()
    return re.sub(r"\d+", "#", compact)


def _detect_repeated_headers_footers(blocks: list[Block], page_count: int | None) -> set[int]:
    """Devuelve los índices de bloques que son encabezados o pies repetidos en >50% de páginas."""
    if page_count is None or page_count < 2:
        return set()

    by_page: dict[int, list[tuple[int, Block]]] = {}
    for idx, block in enumerate(blocks):
        if block.page is not None and block.type != BlockType.TABLE:
            by_page.setdefault(block.page, []).append((idx, block))

    if len(by_page) < 2:
        return set()

    top_candidates: list[tuple[int, str]] = []
    bottom_candidates: list[tuple[int, str]] = []
    to_remove: set[int] = set()

    for page_items in by_page.values():
        first_idx, first_block = page_items[0]
        first_clean = first_block.text.strip()
        if len(first_clean) <= 120:
            if _PAGE_NUMBER_LINE_RE.match(first_clean):
                to_remove.add(first_idx)
            else:
                top_candidates.append((first_idx, _header_footer_fingerprint(first_clean)))

        last_idx, last_block = page_items[-1]
        last_clean = last_block.text.strip()
        if len(last_clean) <= 120:
            if _PAGE_NUMBER_LINE_RE.match(last_clean):
                to_remove.add(last_idx)
            elif last_idx != first_idx:
                bottom_candidates.append((last_idx, _header_footer_fingerprint(last_clean)))

    threshold = page_count / 2.0

    top_counts = Counter(fp for _, fp in top_candidates if fp)
    for idx, fp in top_candidates:
        if top_counts[fp] > threshold:
            to_remove.add(idx)

    bottom_counts = Counter(fp for _, fp in bottom_candidates if fp)
    for idx, fp in bottom_candidates:
        if bottom_counts[fp] > threshold:
            to_remove.add(idx)

    return to_remove


def normalize_document(doc: ParsedDocument) -> ParsedDocument:
    """Limpia encabezados/pies repetidos y normaliza el texto de cada bloque."""
    excluded_indices = _detect_repeated_headers_footers(doc.blocks, doc.page_count)
    normalized_blocks: list[Block] = []

    for idx, block in enumerate(doc.blocks):
        if idx in excluded_indices:
            continue

        if block.type == BlockType.TABLE:
            table_text = block.text.replace("\u00a0", " ").strip()
            if table_text:
                normalized_blocks.append(
                    Block(type=BlockType.TABLE, text=table_text, page=block.page)
                )
            continue

        text = _normalize_prose_text(block.text)
        if not text:
            continue

        normalized_blocks.append(
            Block(
                type=block.type,
                text=text,
                page=block.page,
                level=block.level if block.type == BlockType.HEADING else None,
            )
        )

    return ParsedDocument(
        blocks=normalized_blocks,
        page_count=doc.page_count,
        metadata=dict(doc.metadata),
    )
