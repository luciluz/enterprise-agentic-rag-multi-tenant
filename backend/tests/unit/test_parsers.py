"""Tests unitarios para los parsers de PDF, DOCX, Markdown y TXT usando fixtures reales."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

from copiloto.domain.errors import UnsupportedMediaTypeError
from copiloto.ingestion.blocks import BlockType
from copiloto.ingestion.normalizer import normalize_document
from copiloto.ingestion.outline import build_outline, deterministic_summary
from copiloto.ingestion.parsers.base import (
    DOCX_MIME,
    MARKDOWN_MIME,
    PDF_MIME,
    TEXT_MIME,
    detect_mime_type,
    get_parser,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


def test_pdf_parser_extracts_pages_markdown_table_and_normalizer_strips_headers() -> None:
    """El PDF fixture da páginas 1 y 2, tabla Markdown y elimina headers/footers repetidos."""
    raw = (FIXTURES_DIR / "sample.pdf").read_bytes()
    assert detect_mime_type(raw, "sample.pdf") == PDF_MIME

    parsed = get_parser(PDF_MIME).parse(raw, "sample.pdf")
    normalized = normalize_document(parsed)

    assert normalized.page_count == 2
    pages_present = {b.page for b in normalized.blocks}
    assert pages_present == {1, 2}

    tables = [b for b in normalized.blocks if b.type == BlockType.TABLE]
    assert len(tables) == 1
    assert tables[0].page == 1
    assert "| Código | Producto | Unidad mínima | Precio lista |" in tables[0].text
    assert "ALM-ACE-0450" in tables[0].text
    assert "LIM-LAV-2210" in tables[0].text

    # Las celdas de la tabla no deben duplicarse como párrafos sueltos
    prose_texts = " ".join(b.text for b in normalized.blocks if b.type != BlockType.TABLE)
    assert "ALM-ACE-0450" not in prose_texts

    # El header y footer repetidos en las 2 páginas deben haberse limpiado
    all_texts = " ".join(b.text for b in normalized.blocks)
    assert "Manual Interno" not in all_texts
    assert "Página 1 de 2" not in all_texts

    page_2_headings = [b for b in normalized.blocks if b.page == 2 and b.type == BlockType.HEADING]
    assert any("2. Devoluciones y Formularios" in h.text for h in page_2_headings)


def test_docx_parser_preserves_body_order_headings_lists_and_tables() -> None:
    """El DOCX respeta el orden exacto de headings, párrafos, listas y tabla sin páginas."""
    raw = (FIXTURES_DIR / "sample.docx").read_bytes()
    assert detect_mime_type(raw, "sample.docx") == DOCX_MIME

    parsed = normalize_document(get_parser(DOCX_MIME).parse(raw, "sample.docx"))
    assert parsed.page_count is None
    assert all(b.page is None for b in parsed.blocks)

    types_in_order = [b.type for b in parsed.blocks]
    assert types_in_order == [
        BlockType.HEADING,
        BlockType.PARAGRAPH,
        BlockType.LIST_ITEM,
        BlockType.LIST_ITEM,
        BlockType.TABLE,
        BlockType.HEADING,
        BlockType.PARAGRAPH,
    ]
    assert parsed.blocks[0].level == 1
    assert parsed.blocks[5].level == 2
    assert "| Formulario | Tope | Aprobador |" in parsed.blocks[4].text
    assert "FR-DEV-03" in parsed.blocks[4].text


def test_markdown_parser_reads_front_matter_table_and_outline() -> None:
    """El MD extrae el front-matter YAML, la tabla GFM, el outline y el summary."""
    raw = (FIXTURES_DIR / "sample.md").read_bytes()
    assert detect_mime_type(raw, "sample.md") == MARKDOWN_MIME

    parsed = normalize_document(get_parser(MARKDOWN_MIME).parse(raw, "sample.md"))
    assert parsed.metadata["slug"] == "manual-zonas"
    assert parsed.metadata["category"] == "logistica"

    tables = [b for b in parsed.blocks if b.type == BlockType.TABLE]
    assert len(tables) == 1
    assert "| Z5 | 11:00 | $300.000 |" in tables[0].text

    outline = build_outline(parsed)
    assert [(o.level, o.title) for o in outline] == [
        (1, "1. Zonas de Reparto"),
        (2, "1.1 Días Feriados"),
    ]
    assert deterministic_summary(parsed) == "Zonas de reparto, horarios de corte y costos de envío."


def test_text_parser_detects_uppercase_and_numbered_headings() -> None:
    """El TXT reconoce títulos en mayúsculas, secciones numeradas, párrafos y viñetas."""
    raw = (FIXTURES_DIR / "sample.txt").read_bytes()
    assert detect_mime_type(raw, "sample.txt") == TEXT_MIME

    parsed = normalize_document(get_parser(TEXT_MIME).parse(raw, "sample.txt"))
    headings = [b for b in parsed.blocks if b.type == BlockType.HEADING]
    assert [h.text for h in headings] == [
        "CODIGO DE CONDUCTA Y REGALOS",
        "1. CONFLICTOS DE INTERES",
    ]
    list_items = [b for b in parsed.blocks if b.type == BlockType.LIST_ITEM]
    assert len(list_items) == 2


def test_detect_mime_rejects_unsupported_formats() -> None:
    """Rechaza extensiones no permitidas o binarios desconocidos."""
    with pytest.raises(UnsupportedMediaTypeError):
        detect_mime_type(b"col1,col2\n1,2\n", "tabla.csv")

    with pytest.raises(UnsupportedMediaTypeError):
        detect_mime_type(b"\x00\x01\x02\x03binary", "enganoso.txt")


def test_pdf_body_is_not_heading_when_tables_dominate_with_smaller_font() -> None:
    """La fuente chica de las tablas no debe convertir las líneas del cuerpo en headings."""
    styles = getSampleStyleSheet()
    rows = [[f"COD-{i:03d}", f"Descripción larga del artículo {i}"] for i in range(40)]
    table = Table(rows)
    table.setStyle(
        TableStyle([("GRID", (0, 0), (-1, -1), 0.5, "black"), ("FONTSIZE", (0, 0), (-1, -1), 8)])
    )
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4).build(
        [
            Paragraph("1. Alcance", styles["Heading1"]),
            Paragraph(
                "Este párrafo del cuerpo ocupa varias líneas del documento. " * 5,
                styles["BodyText"],
            ),
            table,
        ]
    )

    parsed = get_parser(PDF_MIME).parse(buf.getvalue(), "tablas.pdf")
    headings = [b.text for b in parsed.blocks if b.type == BlockType.HEADING]
    assert headings == ["1. Alcance"]
