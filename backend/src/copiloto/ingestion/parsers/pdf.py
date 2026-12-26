"""Parser de PDF con pdfplumber: tablas en Markdown y detección heurística de secciones."""

from __future__ import annotations

import io
import re
import statistics
from typing import Any, ClassVar

import pdfplumber

from copiloto.domain.errors import DocumentParseError
from copiloto.ingestion.blocks import Block, BlockType, ParsedDocument, format_markdown_table

_NUMBERED_HEADING_RE = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+[A-ZÁÉÍÓÚÜÑ]")
_BULLET_RE = re.compile(r"^(?:[-•*▪◦]|\([a-z0-9]+\)|[a-z]\))\s+(.*)$")


def _inside_any_bbox(
    obj: dict[str, Any],
    bboxes: list[tuple[float, float, float, float]],
    tol: float = 1.5,
) -> bool:
    """Determina si el centro de un glifo o elemento cae dentro de alguna tabla."""
    if "x0" not in obj or "top" not in obj:
        return False
    x0 = float(obj["x0"])
    x1 = float(obj.get("x1", x0))
    top = float(obj["top"])
    bottom = float(obj.get("bottom", top))
    cx = (x0 + x1) / 2.0
    cy = (top + bottom) / 2.0
    return any(
        (bx0 - tol) <= cx <= (bx1 + tol) and (btop - tol) <= cy <= (bbot + tol)
        for bx0, btop, bx1, bbot in bboxes
    )


def _classify_heading(text: str, max_size: float, median_size: float) -> int | None:
    """Devuelve el nivel de heading (1..6) si la línea es un título por numeración o tamaño."""
    clean = text.strip()
    if not clean or len(clean) > 130:
        return None

    m = _NUMBERED_HEADING_RE.match(clean)
    if m and not clean.endswith("."):
        depth = len(m.group(1).split("."))
        return min(6, max(1, depth))

    if median_size > 0 and max_size >= median_size * 1.32:
        return 1
    if median_size > 0 and max_size >= median_size * 1.15 and not clean.endswith("."):
        return 2
    return None


class PdfParser:
    """Extrae bloques ordenados por posición vertical y página desde documentos PDF."""

    mime_types: ClassVar[frozenset[str]] = frozenset({"application/pdf"})

    def parse(self, data: bytes, filename: str) -> ParsedDocument:
        """Parsea bytes PDF preservando número de página (1-based) y tablas Markdown."""
        try:
            pdf = pdfplumber.open(io.BytesIO(data))
        except Exception as exc:
            raise DocumentParseError(f"No se pudo abrir el PDF '{filename}': {exc}") from exc

        blocks: list[Block] = []
        with pdf:
            page_count = len(pdf.pages)
            median_size = self._median_body_size(pdf.pages)

            for page_idx, page in enumerate(pdf.pages):
                page_num = page_idx + 1
                blocks.extend(self._parse_page(page, page_num, median_size))

        return ParsedDocument(blocks=blocks, page_count=page_count, metadata={})

    @staticmethod
    def _median_body_size(pages: list[Any]) -> float:
        """Mediana del tamaño de fuente fuera de tablas (o de todo el texto si solo hay tablas).

        Las tablas suelen usar una fuente menor: si se incluyeran, en un PDF con muchas tablas
        cada línea del cuerpo superaría el umbral y se clasificaría como heading.
        """
        body_sizes: list[float] = []
        all_sizes: list[float] = []
        for page in pages:
            bboxes = [
                (float(b[0]), float(b[1]), float(b[2]), float(b[3]))
                for b in (tbl.bbox for tbl in page.find_tables())
            ]
            for ch in page.chars:
                if not str(ch.get("text", "")).strip() or "size" not in ch:
                    continue
                size = float(ch["size"])
                all_sizes.append(size)
                if not _inside_any_bbox(ch, bboxes):
                    body_sizes.append(size)
        sizes = body_sizes or all_sizes
        return statistics.median(sizes) if sizes else 0.0

    def _parse_page(self, page: Any, page_num: int, median_size: float) -> list[Block]:
        found_tables = page.find_tables()
        bboxes: list[tuple[float, float, float, float]] = []
        positioned_items: list[tuple[float, str, Any]] = []

        for tbl in found_tables:
            bbox = tuple(float(v) for v in tbl.bbox)
            raw_rows = tbl.extract() or []
            str_rows = [[str(cell) if cell is not None else "" for cell in row] for row in raw_rows]
            md_table = format_markdown_table(str_rows)
            if md_table:
                bboxes.append((bbox[0], bbox[1], bbox[2], bbox[3]))
                positioned_items.append(
                    (bbox[1], "table", Block(type=BlockType.TABLE, text=md_table, page=page_num))
                )

        filtered = page.filter(lambda obj: not _inside_any_bbox(obj, bboxes)) if bboxes else page
        text_lines: list[dict[str, Any]] = filtered.extract_text_lines(layout=False) or []
        for line in text_lines:
            txt = str(line.get("text", "")).strip()
            if txt:
                positioned_items.append((float(line.get("top", 0.0)), "line", line))

        positioned_items.sort(key=lambda item: item[0])

        page_blocks: list[Block] = []
        para_lines: list[str] = []
        prev_bottom: float | None = None
        prev_height: float = 12.0

        def flush_paragraph() -> None:
            nonlocal para_lines, prev_bottom
            if para_lines:
                joined = "\n".join(para_lines)
                page_blocks.append(Block(type=BlockType.PARAGRAPH, text=joined, page=page_num))
                para_lines = []
            prev_bottom = None

        for _, kind, payload in positioned_items:
            if kind == "table":
                flush_paragraph()
                page_blocks.append(payload)
                continue

            line_dict: dict[str, Any] = payload
            line_text = str(line_dict.get("text", "")).strip()
            chars: list[dict[str, Any]] = line_dict.get("chars") or []
            max_size = (
                max((float(c.get("size", median_size)) for c in chars), default=median_size)
                if chars
                else median_size
            )
            top = float(line_dict.get("top", 0.0))
            bottom = float(line_dict.get("bottom", top + 12.0))
            height = max(6.0, bottom - top)

            heading_level = _classify_heading(line_text, max_size, median_size)
            if heading_level is not None:
                flush_paragraph()
                page_blocks.append(
                    Block(
                        type=BlockType.HEADING,
                        text=line_text,
                        page=page_num,
                        level=heading_level,
                    )
                )
                continue

            bullet_match = _BULLET_RE.match(line_text)
            if bullet_match:
                flush_paragraph()
                page_blocks.append(
                    Block(
                        type=BlockType.LIST_ITEM,
                        text=bullet_match.group(1).strip(),
                        page=page_num,
                    )
                )
                continue

            if prev_bottom is not None and (top - prev_bottom) > max(prev_height, height) * 0.75:
                flush_paragraph()

            para_lines.append(line_text)
            prev_bottom = bottom
            prev_height = height

        flush_paragraph()
        return page_blocks
