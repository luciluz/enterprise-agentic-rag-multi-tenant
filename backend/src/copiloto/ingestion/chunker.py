"""Chunking consciente de secciones y tablas sin solapamiento y con offsets exactos."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from copiloto.ingestion.blocks import Block, BlockType, ParsedDocument
from copiloto.ingestion.codes import extract_codes


def estimate_tokens(text: str) -> int:
    """Estimación determinista de tokens: ceil(len(text) / 4)."""
    if not text:
        return 0
    return math.ceil(len(text) / 4)


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    """Chunk estructurado listo para calcular embeddings y persistir en PostgreSQL."""

    index: int
    content: str
    embed_text: str
    section_path: list[str]
    section_title: str
    page_start: int | None
    page_end: int | None
    block_types: list[str]
    char_start: int
    char_end: int
    codes: list[str]
    token_estimate: int


@dataclass(frozen=True, slots=True)
class _RenderedUnit:
    """Unidad atómica en Markdown que compone content_md y se agrupa en rebanadas contiguas."""

    md: str
    block_type: BlockType
    page: int | None
    section_path: tuple[str, ...]
    major_section_id: int


def _split_oversized_table(table_md: str, max_tokens: int) -> list[str]:
    """Divide una tabla que supera max_tokens por filas repitiendo el encabezado en cada parte."""
    lines = [line for line in table_md.splitlines() if line.strip()]
    if len(lines) <= 2 or estimate_tokens(table_md) <= max_tokens:
        return [table_md]

    header_block = "\n".join(lines[:2])
    data_rows = lines[2:]
    parts: list[str] = []
    current_rows: list[str] = []

    for row in data_rows:
        candidate_rows = [*current_rows, row]
        candidate_text = header_block + "\n" + "\n".join(candidate_rows)
        if current_rows and estimate_tokens(candidate_text) > max_tokens:
            parts.append(header_block + "\n" + "\n".join(current_rows))
            current_rows = [row]
        else:
            current_rows = candidate_rows

    if current_rows:
        parts.append(header_block + "\n" + "\n".join(current_rows))

    return parts


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _split_oversized_prose(text: str, max_tokens: int) -> list[str]:
    """Divide un párrafo muy largo por oraciones o palabras para respetar max_tokens."""
    if estimate_tokens(text) <= max_tokens:
        return [text]

    max_chars = max_tokens * 4
    sentences = _SENTENCE_SPLIT_RE.split(text)
    parts: list[str] = []
    current = ""

    for sentence in sentences:
        if not sentence:
            continue
        if len(sentence) > max_chars:
            if current:
                parts.append(current)
                current = ""
            words = sentence.split(" ")
            buf = ""
            for word in words:
                candidate = f"{buf} {word}".strip() if buf else word
                if buf and len(candidate) > max_chars:
                    parts.append(buf)
                    buf = word
                else:
                    buf = candidate
            if buf:
                parts.append(buf)
            continue

        candidate = f"{current} {sentence}" if current else sentence
        if current and len(candidate) > max_chars:
            parts.append(current)
            current = sentence
        else:
            current = candidate

    if current:
        parts.append(current)
    return parts or [text]


def _render_block_parts(block: Block, max_tokens: int) -> list[str]:
    """Convierte un Block en una o más cadenas Markdown sin cortar tablas por la mitad."""
    if block.type == BlockType.HEADING:
        lvl = min(6, max(1, block.level or 1))
        return [f"{'#' * lvl} {block.text.strip()}"]

    if block.type == BlockType.LIST_ITEM:
        raw = block.text.strip()
        prefixed = raw if raw.startswith("- ") else f"- {raw}"
        return _split_oversized_prose(prefixed, max_tokens)

    if block.type == BlockType.TABLE:
        return _split_oversized_table(block.text.strip(), max_tokens)

    return _split_oversized_prose(block.text.strip(), max_tokens)


class StructureAwareChunker:
    """Agrupa bloques por sección respetando tablas y garantizando offsets exactos en content_md."""

    def __init__(
        self,
        target_tokens: int = 400,
        max_tokens: int = 700,
        min_tokens: int = 80,
    ) -> None:
        if not (0 < min_tokens <= target_tokens <= max_tokens):
            raise ValueError("Se requiere 0 < min_tokens <= target_tokens <= max_tokens")
        self.target_tokens = target_tokens
        self.max_tokens = max_tokens
        self.min_tokens = min_tokens

    def chunk(self, doc: ParsedDocument, title: str) -> tuple[str, list[ChunkDraft]]:
        """Renderiza content_md completo y produce la lista determinista de ChunkDraft."""
        units = self._build_units(doc)
        if not units:
            return "", []

        content_md, offsets = self._assemble_markdown_and_offsets(units)
        slices = self._group_unit_slices(units)
        slices = self._merge_small_slices(units, slices)

        drafts: list[ChunkDraft] = []
        for idx, (start_u, end_u) in enumerate(slices):
            group = units[start_u : end_u + 1]
            char_start = offsets[start_u][0]
            char_end = offsets[end_u][1]
            chunk_text = content_md[char_start:char_end]

            section_path = self._resolve_section_path(group)
            section_title = section_path[-1] if section_path else ""
            pages = [u.page for u in group if u.page is not None]
            page_start = min(pages) if pages else None
            page_end = max(pages) if pages else None

            block_types: list[str] = []
            for u in group:
                bt = u.block_type.value
                if bt not in block_types:
                    block_types.append(bt)

            page_label = "-"
            if page_start is not None and page_end is not None:
                page_label = (
                    str(page_start) if page_start == page_end else f"{page_start}-{page_end}"
                )

            section_display = " > ".join(section_path)
            embed_text = (
                f"Documento: {title}\n"
                f"Sección: {section_display}\n"
                f"Página: {page_label}\n\n"
                f"{chunk_text}"
            )

            drafts.append(
                ChunkDraft(
                    index=idx,
                    content=chunk_text,
                    embed_text=embed_text,
                    section_path=section_path,
                    section_title=section_title,
                    page_start=page_start,
                    page_end=page_end,
                    block_types=block_types,
                    char_start=char_start,
                    char_end=char_end,
                    codes=extract_codes(chunk_text),
                    token_estimate=estimate_tokens(chunk_text),
                )
            )

        return content_md, drafts

    def _build_units(self, doc: ParsedDocument) -> list[_RenderedUnit]:
        heading_stack: list[tuple[int, str]] = []
        major_section_id = 0
        units: list[_RenderedUnit] = []

        for block in doc.blocks:
            if not block.text or not block.text.strip():
                continue

            if block.type == BlockType.HEADING:
                lvl = min(6, max(1, block.level or 1))
                if lvl <= 2 and units:
                    major_section_id += 1
                while heading_stack and heading_stack[-1][0] >= lvl:
                    heading_stack.pop()
                heading_stack.append((lvl, block.text.strip()))

            current_path = tuple(h_text for _, h_text in heading_stack)
            for part_md in _render_block_parts(block, self.max_tokens):
                if part_md:
                    units.append(
                        _RenderedUnit(
                            md=part_md,
                            block_type=block.type,
                            page=block.page,
                            section_path=current_path,
                            major_section_id=major_section_id,
                        )
                    )
        return units

    @staticmethod
    def _assemble_markdown_and_offsets(
        units: list[_RenderedUnit],
    ) -> tuple[str, list[tuple[int, int]]]:
        offsets: list[tuple[int, int]] = []
        parts: list[str] = []
        cursor = 0

        for idx, unit in enumerate(units):
            if idx > 0:
                parts.append("\n\n")
                cursor += 2
            start = cursor
            parts.append(unit.md)
            cursor += len(unit.md)
            offsets.append((start, cursor))

        return "".join(parts), offsets

    @staticmethod
    def _slice_tokens(units: list[_RenderedUnit], start_u: int, end_u: int) -> int:
        total_chars = sum(len(units[i].md) for i in range(start_u, end_u + 1))
        total_chars += 2 * (end_u - start_u)
        return math.ceil(total_chars / 4)

    def _group_unit_slices(self, units: list[_RenderedUnit]) -> list[tuple[int, int]]:
        slices: list[tuple[int, int]] = []
        cur_start = 0

        for idx in range(1, len(units)):
            prev_major = units[cur_start].major_section_id
            unit = units[idx]

            # Un heading de nivel <= 2 incrementa major_section_id y siempre abre un chunk nuevo.
            if unit.major_section_id != prev_major:
                slices.append((cur_start, idx - 1))
                cur_start = idx
                continue

            combined_tokens = self._slice_tokens(units, cur_start, idx)
            only_headings_so_far = all(
                units[k].block_type == BlockType.HEADING for k in range(cur_start, idx)
            )

            # Si solo hay encabezados acumulados, se unen al primer bloque de contenido
            # (p. ej. una tabla grande) siempre que no supere max_tokens.
            limit = self.max_tokens if only_headings_so_far else self.target_tokens
            if combined_tokens > limit:
                slices.append((cur_start, idx - 1))
                cur_start = idx

        slices.append((cur_start, len(units) - 1))
        return slices

    def _merge_small_slices(
        self,
        units: list[_RenderedUnit],
        slices: list[tuple[int, int]],
    ) -> list[tuple[int, int]]:
        """Fusiona chunks de menos de min_tokens con el siguiente de la misma sección."""
        if len(slices) <= 1:
            return slices

        merged: list[tuple[int, int]] = []
        i = 0
        while i < len(slices):
            start_u, end_u = slices[i]
            tokens = self._slice_tokens(units, start_u, end_u)
            section_id = units[start_u].major_section_id

            if tokens < self.min_tokens and i + 1 < len(slices):
                next_start, next_end = slices[i + 1]
                if units[next_start].major_section_id == section_id:
                    combined = self._slice_tokens(units, start_u, next_end)
                    if combined <= self.max_tokens:
                        slices[i + 1] = (start_u, next_end)
                        i += 1
                        continue

            merged.append((start_u, end_u))
            i += 1

        # Si el último chunk de una sección quedó por debajo de min_tokens, lo unimos al previo
        # de esa misma sección sin exceder max_tokens.
        final_slices: list[tuple[int, int]] = []
        for start_u, end_u in merged:
            if final_slices:
                prev_start, _ = final_slices[-1]
                same_section = units[prev_start].major_section_id == units[start_u].major_section_id
                cur_tokens = self._slice_tokens(units, start_u, end_u)
                if same_section and cur_tokens < self.min_tokens:
                    combined = self._slice_tokens(units, prev_start, end_u)
                    if combined <= self.max_tokens:
                        final_slices[-1] = (prev_start, end_u)
                        continue
            final_slices.append((start_u, end_u))

        return final_slices

    @staticmethod
    def _resolve_section_path(group: list[_RenderedUnit]) -> list[str]:
        best: tuple[str, ...] = ()
        for unit in group:
            if unit.section_path and (not best or len(unit.section_path) >= len(best)):
                best = unit.section_path
        return list(best)
