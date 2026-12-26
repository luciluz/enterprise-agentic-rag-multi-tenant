"""Tests unitarios para StructureAwareChunker: tablas, headings, offsets y determinismo."""

from __future__ import annotations

from pathlib import Path

from copiloto.ingestion.blocks import Block, BlockType, ParsedDocument, format_markdown_table
from copiloto.ingestion.chunker import ChunkDraft, StructureAwareChunker
from copiloto.ingestion.normalizer import normalize_document
from copiloto.ingestion.parsers.base import detect_mime_type, get_parser

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


def _assert_offset_invariant(content_md: str, chunks: list[ChunkDraft]) -> None:
    """Verifica que cada chunk coincida exactamente con su rebanada en content_md."""
    assert chunks
    for idx, chunk in enumerate(chunks):
        assert chunk.index == idx
        assert 0 <= chunk.char_start < chunk.char_end <= len(content_md)
        assert content_md[chunk.char_start : chunk.char_end] == chunk.content


def test_table_is_never_cut_when_under_max_tokens() -> None:
    """Una tabla que cabe en max_tokens permanece íntegra en un solo chunk."""
    rows = [["SKU", "Descripción", "Precio"]]
    for i in range(12):
        rows.append([f"ALM-PRO-{1000 + i}", f"Producto mayorista número {i}", f"${1000 * (i + 1)}"])
    table_md = format_markdown_table(rows)

    doc = ParsedDocument(
        blocks=[
            Block(type=BlockType.HEADING, text="1. Catálogo Vigente", page=1, level=1),
            Block(
                type=BlockType.PARAGRAPH,
                text="Listado general de artículos de almacén con precios mayoristas. " * 12,
                page=1,
            ),
            Block(type=BlockType.TABLE, text=table_md, page=1),
        ],
        page_count=1,
    )

    chunker = StructureAwareChunker(target_tokens=180, max_tokens=500, min_tokens=40)
    content_md, chunks = chunker.chunk(doc, "Lista de Precios")

    _assert_offset_invariant(content_md, chunks)
    table_chunks = [c for c in chunks if "table" in c.block_types]
    assert len(table_chunks) == 1
    assert table_md in table_chunks[0].content


def test_oversized_table_splits_by_rows_repeating_header() -> None:
    """Una tabla mayor a max_tokens se divide por filas repitiendo el encabezado."""
    header = ["Código", "Detalle comercial", "Condición"]
    rows = [header]
    for i in range(45):
        rows.append(
            [
                f"LIM-LAV-{2000 + i}",
                f"Presentación industrial bidón reforzado lote {i}",
                "Entrega en 48 h hábiles",
            ]
        )
    huge_table = format_markdown_table(rows)

    doc = ParsedDocument(
        blocks=[
            Block(type=BlockType.HEADING, text="1. Tabla Completa", page=2, level=1),
            Block(type=BlockType.TABLE, text=huge_table, page=2),
        ],
        page_count=2,
    )

    chunker = StructureAwareChunker(target_tokens=180, max_tokens=260, min_tokens=40)
    content_md, chunks = chunker.chunk(doc, "Catálogo Industrial")

    _assert_offset_invariant(content_md, chunks)
    assert len(chunks) >= 3

    expected_header = "| Código | Detalle comercial | Condición |\n| --- | --- | --- |"
    table_chunks = [c for c in chunks if "table" in c.block_types]
    assert len(table_chunks) >= 3
    for tc in table_chunks:
        assert expected_header in tc.content
        assert tc.token_estimate <= 260


def test_level_1_and_2_headings_always_open_new_chunks_and_preserve_hierarchy() -> None:
    """Headings de nivel 1 y 2 abren chunk nuevo; nivel 3 se mantiene dentro de la sección."""
    doc = ParsedDocument(
        blocks=[
            Block(type=BlockType.HEADING, text="1. Logística", page=1, level=1),
            Block(
                type=BlockType.PARAGRAPH,
                text="Reglas generales de despacho para todas las zonas del país.",
                page=1,
            ),
            Block(type=BlockType.HEADING, text="1.1 Zona Norte", page=1, level=2),
            Block(
                type=BlockType.PARAGRAPH,
                text="El horario de corte general es a las 14:00 horas.",
                page=1,
            ),
            Block(type=BlockType.HEADING, text="1.1.1 Excepción Feriados", page=1, level=3),
            Block(
                type=BlockType.PARAGRAPH,
                text="En vísperas de feriado el corte se adelanta dos horas.",
                page=1,
            ),
            Block(type=BlockType.HEADING, text="2. Devoluciones", page=2, level=1),
            Block(
                type=BlockType.PARAGRAPH,
                text="Usar formulario FR-DEV-03 dentro de los plazos establecidos.",
                page=2,
            ),
        ],
        page_count=2,
    )

    chunker = StructureAwareChunker(target_tokens=400, max_tokens=700, min_tokens=80)
    content_md, chunks = chunker.chunk(doc, "Manual Operativo")

    _assert_offset_invariant(content_md, chunks)
    assert len(chunks) == 3
    assert chunks[0].section_path == ["1. Logística"]
    assert chunks[1].section_path == ["1. Logística", "1.1 Zona Norte", "1.1.1 Excepción Feriados"]
    assert "### 1.1.1 Excepción Feriados" in chunks[1].content
    assert chunks[2].section_path == ["2. Devoluciones"]
    assert chunks[2].codes == ["FR-DEV-03"]


def test_chunker_is_deterministic_and_valid_across_all_fixtures() -> None:
    """Ejecutar chunk() dos veces sobre cada fixture da resultados idénticos y offsets exactos."""
    chunker = StructureAwareChunker()
    for fixture_name in ("sample.pdf", "sample.docx", "sample.md", "sample.txt"):
        raw = (FIXTURES_DIR / fixture_name).read_bytes()
        mime = detect_mime_type(raw, fixture_name)
        doc = normalize_document(get_parser(mime).parse(raw, fixture_name))

        md_1, chunks_1 = chunker.chunk(doc, fixture_name)
        md_2, chunks_2 = chunker.chunk(doc, fixture_name)

        assert md_1 == md_2
        assert chunks_1 == chunks_2
        _assert_offset_invariant(md_1, chunks_1)
