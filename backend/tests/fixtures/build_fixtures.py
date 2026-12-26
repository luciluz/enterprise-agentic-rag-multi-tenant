"""Generador determinista de los archivos fixture para tests unitarios y de integración."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import docx
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FIXTURES_DIR = Path(__file__).resolve().parent


def build_sample_pdf(path: Path) -> None:
    """Genera un PDF de 2 páginas con encabezados/pies repetidos, secciones y tabla."""
    styles = getSampleStyleSheet()
    h1_style = ParagraphStyle(
        "Heading1Custom",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=20,
        spaceAfter=10,
    )
    body_style = ParagraphStyle(
        "BodyCustom",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=10,
        leading=14,
        spaceAfter=10,
    )

    def _draw_header_footer(canvas_obj: object, doc_obj: object) -> None:
        from reportlab.pdfgen.canvas import Canvas

        assert isinstance(canvas_obj, Canvas)
        page_no = canvas_obj.getPageNumber()
        canvas_obj.saveState()
        canvas_obj.setFont("Helvetica", 8)
        canvas_obj.drawString(50, A4[1] - 30, "Distribuidora del Sur - Manual Interno")
        canvas_obj.drawString(50, 28, f"Página {page_no} de 2")
        canvas_obj.restoreState()

    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        topMargin=55,
        bottomMargin=50,
        leftMargin=50,
        rightMargin=50,
        invariant=1,
    )

    table_data = [
        ["Código", "Producto", "Unidad mínima", "Precio lista"],
        ["ALM-ACE-0450", "Aceite girasol 900 ml", "3 cajas", "$24.500"],
        ["LIM-LAV-2210", "Lavandina 2 L", "5 cajas", "$18.200"],
    ]
    table = Table(table_data, colWidths=[105, 170, 100, 95])
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.75, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )

    story = [
        Paragraph("1. Política de Precios y Catálogo", h1_style),
        Paragraph(
            "Los pedidos confirmados mantienen precios congelados por 72 horas según Art. 5.3.",
            body_style,
        ),
        Spacer(1, 8),
        table,
        PageBreak(),
        Paragraph("2. Devoluciones y Formularios", h1_style),
        Paragraph(
            "Toda devolución requiere el formulario FR-DEV-03 dentro de los 10 días corridos.",
            body_style,
        ),
    ]
    doc.build(story, onFirstPage=_draw_header_footer, onLaterPages=_draw_header_footer)


def build_sample_docx(path: Path) -> None:
    """Genera un DOCX con headings jerárquicos, lista, tabla intercalada y metadatos fijos."""
    document = docx.Document()
    fixed_dt = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    document.core_properties.created = fixed_dt
    document.core_properties.modified = fixed_dt
    document.core_properties.author = "Copiloto Interno"

    document.add_heading("1. Procedimiento de Devoluciones", level=1)
    document.add_paragraph(
        "Para reclamos logísticos se aplica el procedimiento PRO-LOG-014 vigente."
    )
    document.add_paragraph("Productos secos: hasta 10 días corridos", style="List Bullet")
    document.add_paragraph(
        "Frescos: hasta 48 horas con registro térmico",
        style="List Bullet",
    )

    rows = [
        ("Formulario", "Tope", "Aprobador"),
        ("FR-DEV-03", "Hasta $500.000", "Vendedor"),
        ("FA-07", "Más de $500.000", "Supervisor"),
    ]
    tbl = document.add_table(rows=len(rows), cols=3)
    for r_idx, row_vals in enumerate(rows):
        for c_idx, val in enumerate(row_vals):
            tbl.rows[r_idx].cells[c_idx].text = val

    document.add_heading("1.1 Excepciones de Cadena de Frío", level=2)
    document.add_paragraph("Sin registro de temperatura en el remito no se acepta la mercadería.")
    document.save(str(path))


def build_sample_md(path: Path) -> None:
    """Genera un Markdown con front-matter YAML, secciones y tabla GFM."""
    content = """---
slug: manual-zonas
title: Manual de Zonas de Entrega
category: logistica
summary: Zonas de reparto, horarios de corte y costos de envío.
---
# 1. Zonas de Reparto

El reparto se organiza en zonas geográficas con horarios de corte estrictos.

| Zona | Hora de corte | Pedido mínimo |
| --- | --- | --- |
| Z1 | 14:00 | $150.000 |
| Z5 | 11:00 | $300.000 |

## 1.1 Días Feriados

- Los feriados nacionales no hay despacho regular.
- Los pedidos urgentes se reprograman al siguiente día hábil.
"""
    path.write_text(content, encoding="utf-8")


def build_sample_txt(path: Path) -> None:
    """Genera un archivo TXT con títulos en mayúsculas, secciones numeradas y párrafos."""
    content = """CODIGO DE CONDUCTA Y REGALOS

Según Art. 4.2, los empleados solo pueden aceptar obsequios de cortesía de hasta USD 50.
Cualquier regalo que supere ese valor debe declararse mediante el formulario CC-02.

1. CONFLICTOS DE INTERES

Toda relación comercial o familiar con proveedores activos debe informarse a Compliance.

- Declarar participaciones societarias directas
- Abstenerse de intervenir en licitaciones vinculadas
"""
    path.write_text(content, encoding="utf-8")


def build_all() -> None:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    build_sample_pdf(FIXTURES_DIR / "sample.pdf")
    build_sample_docx(FIXTURES_DIR / "sample.docx")
    build_sample_md(FIXTURES_DIR / "sample.md")
    build_sample_txt(FIXTURES_DIR / "sample.txt")


if __name__ == "__main__":
    build_all()
