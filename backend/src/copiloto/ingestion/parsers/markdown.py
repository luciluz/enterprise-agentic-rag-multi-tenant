"""Parser de Markdown con soporte de front-matter YAML y tablas GFM vía markdown-it-py."""

from __future__ import annotations

from typing import Any, ClassVar

import yaml
from markdown_it import MarkdownIt

from copiloto.domain.errors import DocumentParseError
from copiloto.ingestion.blocks import Block, BlockType, ParsedDocument, format_markdown_table


def _decode_markdown(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _extract_front_matter(raw_text: str) -> tuple[dict[str, Any], str]:
    """Separa el front-matter YAML delimitado por --- si está al comienzo del archivo."""
    normalized = raw_text.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        return {}, normalized

    end_idx = normalized.find("\n---\n", 4)
    if end_idx != -1:
        yaml_str = normalized[4:end_idx]
        body = normalized[end_idx + 5 :]
    elif normalized.endswith("\n---"):
        yaml_str = normalized[4:-4]
        body = ""
    else:
        return {}, normalized

    try:
        loaded = yaml.safe_load(yaml_str)
    except yaml.YAMLError as exc:
        raise DocumentParseError(f"Front-matter YAML inválido: {exc}") from exc

    metadata = loaded if isinstance(loaded, dict) else {}
    return metadata, body


class MarkdownParser:
    """Convierte archivos Markdown en bloques tipados conservando tablas y metadatos YAML."""

    mime_types: ClassVar[frozenset[str]] = frozenset({"text/markdown", "text/x-markdown"})

    def parse(self, data: bytes, filename: str) -> ParsedDocument:
        """Extrae front-matter y recorre los tokens de markdown-it con plugin de tablas."""
        raw_text = _decode_markdown(data)
        metadata, body = _extract_front_matter(raw_text)

        md = MarkdownIt("commonmark").enable("table")
        tokens = md.parse(body)

        blocks: list[Block] = []
        heading_level: int | None = None
        in_table = False
        table_rows: list[list[str]] = []
        current_row: list[str] | None = None
        in_cell = False
        cell_parts: list[str] = []

        list_item_depth = 0
        list_item_parts: list[str] = []
        in_paragraph = False
        paragraph_parts: list[str] = []

        for tok in tokens:
            t = tok.type

            if t == "heading_open":
                heading_level = int(tok.tag[1]) if len(tok.tag) == 2 and tok.tag[1].isdigit() else 1
                paragraph_parts = []
            elif t == "heading_close":
                text = " ".join("".join(paragraph_parts).split())
                if text:
                    blocks.append(
                        Block(
                            type=BlockType.HEADING,
                            text=text,
                            page=None,
                            level=heading_level or 1,
                        )
                    )
                heading_level = None
                paragraph_parts = []

            elif t == "table_open":
                in_table = True
                table_rows = []
            elif t == "tr_open" and in_table:
                current_row = []
            elif t in ("th_open", "td_open") and in_table:
                in_cell = True
                cell_parts = []
            elif t in ("th_close", "td_close") and in_table:
                in_cell = False
                if current_row is not None:
                    current_row.append("".join(cell_parts).strip())
                cell_parts = []
            elif t == "tr_close" and in_table:
                if current_row is not None:
                    table_rows.append(current_row)
                current_row = None
            elif t == "table_close":
                in_table = False
                md_table = format_markdown_table(table_rows)
                if md_table:
                    blocks.append(Block(type=BlockType.TABLE, text=md_table, page=None))
                table_rows = []

            elif t == "list_item_open":
                if list_item_depth > 0 and list_item_parts:
                    text = " ".join("".join(list_item_parts).split())
                    if text:
                        blocks.append(Block(type=BlockType.LIST_ITEM, text=text, page=None))
                    list_item_parts = []
                list_item_depth += 1
            elif t == "list_item_close":
                if list_item_parts:
                    text = " ".join("".join(list_item_parts).split())
                    if text:
                        blocks.append(Block(type=BlockType.LIST_ITEM, text=text, page=None))
                    list_item_parts = []
                list_item_depth = max(0, list_item_depth - 1)

            elif t == "paragraph_open" and not in_table and list_item_depth == 0:
                in_paragraph = True
                paragraph_parts = []
            elif t == "paragraph_close" and not in_table and list_item_depth == 0:
                in_paragraph = False
                text = " ".join("".join(paragraph_parts).split())
                if text:
                    blocks.append(Block(type=BlockType.PARAGRAPH, text=text, page=None))
                paragraph_parts = []

            elif t in ("fence", "code_block"):
                code = tok.content.rstrip("\n")
                info = tok.info.strip()
                fenced = f"```{info}\n{code}\n```" if code else ""
                if fenced:
                    blocks.append(Block(type=BlockType.PARAGRAPH, text=fenced, page=None))

            elif t == "inline":
                if in_cell:
                    cell_parts.append(tok.content)
                elif heading_level is not None or in_paragraph:
                    paragraph_parts.append(tok.content)
                elif list_item_depth > 0:
                    if list_item_parts:
                        list_item_parts.append(" ")
                    list_item_parts.append(tok.content)

        return ParsedDocument(blocks=blocks, page_count=None, metadata=metadata)
