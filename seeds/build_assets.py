"""Generador determinista de binarios semilla (PDF, DOCX, MD, TXT) desde seeds/*/sources/*.md."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import docx
import yaml
from markdown_it import MarkdownIt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

SEEDS_ROOT = Path(__file__).resolve().parent
FIXED_ZIP_DT = (2026, 1, 1, 0, 0, 0)
FIXED_DOCX_DT = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
TABLE_FONT_SIZE = 8.0
TABLE_CELL_PADDING = 4


def parse_seed_source(md_path: Path) -> tuple[dict[str, Any], str]:
    """Lee un archivo fuente Markdown separando su front-matter YAML obligatorio y el cuerpo."""
    raw = md_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not raw.startswith("---\n"):
        raise ValueError(f"Falta front-matter YAML en {md_path}")

    end_idx = raw.find("\n---\n", 4)
    if end_idx == -1:
        raise ValueError(f"Front-matter YAML sin cierre en {md_path}")

    meta = yaml.safe_load(raw[4:end_idx])
    if not isinstance(meta, dict):
        raise ValueError(f"Front-matter inválido en {md_path}")

    required = {
        "slug",
        "title",
        "category",
        "allowed_roles",
        "confidentiality",
        "output_format",
        "summary",
    }
    missing = required - set(meta.keys())
    if missing:
        raise ValueError(f"Faltan claves {sorted(missing)} en front-matter de {md_path}")

    body = raw[end_idx + 5 :].strip() + "\n"
    return meta, body


def _parse_markdown_elements(body: str) -> list[tuple[str, Any]]:
    """Convierte el cuerpo Markdown en una secuencia estructurada de elementos para renderizar."""
    md = MarkdownIt("commonmark").enable("table")
    tokens = md.parse(body)

    elements: list[tuple[str, Any]] = []
    heading_level: int | None = None
    in_table = False
    table_rows: list[list[str]] = []
    current_row: list[str] | None = None
    in_cell = False
    cell_buf: list[str] = []
    in_list_item = False
    list_buf: list[str] = []
    in_para = False
    para_buf: list[str] = []

    for tok in tokens:
        t = tok.type
        if t == "heading_open":
            heading_level = int(tok.tag[1]) if len(tok.tag) == 2 and tok.tag[1].isdigit() else 1
            para_buf = []
        elif t == "heading_close":
            txt = " ".join("".join(para_buf).split())
            if txt:
                elements.append(("heading", (heading_level or 1, txt)))
            heading_level = None
            para_buf = []
        elif t == "table_open":
            in_table = True
            table_rows = []
        elif t == "tr_open" and in_table:
            current_row = []
        elif t in ("th_open", "td_open") and in_table:
            in_cell = True
            cell_buf = []
        elif t in ("th_close", "td_close") and in_table:
            in_cell = False
            if current_row is not None:
                current_row.append(" ".join("".join(cell_buf).split()))
            cell_buf = []
        elif t == "tr_close" and in_table:
            if current_row is not None:
                table_rows.append(current_row)
            current_row = None
        elif t == "table_close":
            in_table = False
            if table_rows:
                elements.append(("table", table_rows))
            table_rows = []
        elif t == "list_item_open":
            in_list_item = True
            list_buf = []
        elif t == "list_item_close":
            in_list_item = False
            txt = " ".join("".join(list_buf).split())
            if txt:
                elements.append(("list_item", txt))
            list_buf = []
        elif t == "paragraph_open" and not in_table and not in_list_item:
            in_para = True
            para_buf = []
        elif t == "paragraph_close" and not in_table and not in_list_item:
            in_para = False
            txt = " ".join("".join(para_buf).split())
            if txt:
                elements.append(("paragraph", txt))
            para_buf = []
        elif t == "inline":
            if in_cell:
                cell_buf.append(tok.content)
            elif heading_level is not None or in_para:
                para_buf.append(tok.content)
            elif in_list_item:
                if list_buf:
                    list_buf.append(" ")
                list_buf.append(tok.content)

    return elements


def render_md_bytes(source_path: Path) -> bytes:
    """Devuelve el archivo Markdown normalizado con saltos LF."""
    raw = source_path.read_text(encoding="utf-8").replace("\r\n", "\n").strip() + "\n"
    return raw.encode("utf-8")


def render_txt_bytes(body: str) -> bytes:
    """Transforma elementos Markdown en texto plano estructurado para TextParser."""
    elements = _parse_markdown_elements(body)
    out_blocks: list[str] = []

    for kind, payload in elements:
        if kind == "heading":
            lvl, text = payload
            clean = str(text).strip()
            if lvl == 1 and not re.match(r"^\d+", clean):
                clean = clean.upper()
            out_blocks.append(clean)
        elif kind == "paragraph":
            out_blocks.append(str(payload))
        elif kind == "list_item":
            out_blocks.append(f"- {payload}")
        elif kind == "table":
            rows: list[list[str]] = payload
            table_lines = [" | ".join(r) for r in rows]
            out_blocks.append("\n".join(table_lines))

    return ("\n\n".join(out_blocks).strip() + "\n").encode("utf-8")


def _repack_deterministic_zip(raw_zip: bytes) -> bytes:
    """Reescribe entradas ZIP ordenadas y con timestamp constante para que DOCX sea determinista."""
    src_buf = io.BytesIO(raw_zip)
    dst_buf = io.BytesIO()
    with (
        zipfile.ZipFile(src_buf, "r") as zin,
        zipfile.ZipFile(dst_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout,
    ):
        for name in sorted(zin.namelist()):
            content = zin.read(name)
            info = zipfile.ZipInfo(filename=name, date_time=FIXED_ZIP_DT)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zout.writestr(info, content)
    return dst_buf.getvalue()


def render_docx_bytes(title: str, body: str) -> bytes:
    """Genera un archivo Word (.docx) real con estilos Heading, listas y tablas."""
    document = docx.Document()
    props = document.core_properties
    props.title = title
    props.author = "Copiloto Interno"
    props.created = FIXED_DOCX_DT
    props.modified = FIXED_DOCX_DT
    props.last_printed = FIXED_DOCX_DT
    props.revision = 1

    elements = _parse_markdown_elements(body)
    for kind, payload in elements:
        if kind == "heading":
            lvl, text = payload
            document.add_heading(str(text), level=min(4, max(1, int(lvl))))
        elif kind == "paragraph":
            document.add_paragraph(str(payload))
        elif kind == "list_item":
            document.add_paragraph(str(payload), style="List Bullet")
        elif kind == "table":
            rows: list[list[str]] = payload
            if not rows:
                continue
            n_cols = max(len(r) for r in rows)
            tbl = document.add_table(rows=len(rows), cols=n_cols)
            for r_idx, row_vals in enumerate(rows):
                for c_idx in range(n_cols):
                    val = row_vals[c_idx] if c_idx < len(row_vals) else ""
                    tbl.rows[r_idx].cells[c_idx].text = val

    raw_out = io.BytesIO()
    document.save(raw_out)
    return _repack_deterministic_zip(raw_out.getvalue())


def _compute_col_widths(rows: list[list[str]], total_width: float) -> list[float]:
    """Asigna a cada columna el ancho de su palabra más larga y reparte el resto según el texto.

    El mínimo por palabra evita que reportlab parta códigos como «CON-101» en dos renglones,
    lo que rompería la extracción de códigos al parsear el PDF.
    """
    n_cols = max(len(r) for r in rows)
    min_widths = [0.0] * n_cols
    max_lens = [8] * n_cols
    for r in rows:
        for idx, cell in enumerate(r):
            max_lens[idx] = max(max_lens[idx], min(60, len(cell)))
            for word in cell.split():
                word_width = stringWidth(word, "Helvetica-Bold", TABLE_FONT_SIZE)
                min_widths[idx] = max(min_widths[idx], word_width + 2 * TABLE_CELL_PADDING + 1)

    spare = total_width - sum(min_widths)
    if spare < 0:
        raise ValueError(f"La tabla con encabezado {rows[0]} no entra en el ancho de página")

    # El exponente suaviza diferencias extremas entre códigos cortos y descripciones
    weights = [float(length) ** 0.7 for length in max_lens]
    weight_sum = sum(weights)
    return [m + spare * (w / weight_sum) for m, w in zip(min_widths, weights, strict=True)]


def render_pdf_bytes(title: str, body: str) -> bytes:
    """Genera un PDF multipágina determinista (invariant=1) con tablas reales y encabezados."""
    buf = io.BytesIO()
    styles = getSampleStyleSheet()

    h1_style = ParagraphStyle(
        "SeedH1",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=13.5,
        leading=17,
        spaceBefore=12,
        spaceAfter=6,
    )
    h2_style = ParagraphStyle(
        "SeedH2",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11.5,
        leading=14.5,
        spaceBefore=9,
        spaceAfter=4,
    )
    h3_style = ParagraphStyle(
        "SeedH3",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=13,
        spaceBefore=6,
        spaceAfter=3,
    )
    body_style = ParagraphStyle(
        "SeedBody",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13.5,
        spaceAfter=6,
    )
    bullet_style = ParagraphStyle(
        "SeedBullet",
        parent=body_style,
        leftIndent=12,
        spaceAfter=4,
    )
    th_style = ParagraphStyle(
        "SeedTH",
        parent=body_style,
        fontName="Helvetica-Bold",
        fontSize=TABLE_FONT_SIZE,
        leading=10.0,
        spaceAfter=0,
    )
    td_style = ParagraphStyle(
        "SeedTD",
        parent=body_style,
        fontName="Helvetica",
        fontSize=TABLE_FONT_SIZE,
        leading=10.0,
        spaceAfter=0,
    )

    usable_width = A4[0] - 96.0
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=48,
        rightMargin=48,
        topMargin=52,
        bottomMargin=48,
        title=title,
        author="Copiloto Interno",
        invariant=1,
    )

    def _draw_header_footer(canvas_obj: Any, _doc_obj: Any) -> None:
        canvas_obj.saveState()
        canvas_obj.setFont("Helvetica", 7.5)
        canvas_obj.drawString(48, A4[1] - 28, title[:90])
        canvas_obj.drawString(48, 24, f"Página {canvas_obj.getPageNumber()}")
        canvas_obj.restoreState()

    story: list[Any] = []
    elements = _parse_markdown_elements(body)

    for kind, payload in elements:
        if kind == "heading":
            lvl, text = payload
            style = h1_style if lvl == 1 else (h2_style if lvl == 2 else h3_style)
            story.append(Paragraph(xml_escape(str(text)), style))
        elif kind == "paragraph":
            story.append(Paragraph(xml_escape(str(payload)), body_style))
        elif kind == "list_item":
            story.append(Paragraph(f"- {xml_escape(str(payload))}", bullet_style))
        elif kind == "table":
            rows: list[list[str]] = payload
            if not rows:
                continue
            n_cols = max(len(r) for r in rows)
            col_widths = _compute_col_widths(rows, usable_width)
            flow_rows: list[list[Paragraph]] = []
            for r_idx, r in enumerate(rows):
                padded = r + [""] * (n_cols - len(r))
                cell_style = th_style if r_idx == 0 else td_style
                flow_rows.append([Paragraph(xml_escape(c), cell_style) for c in padded])

            tbl = Table(flow_rows, colWidths=col_widths, repeatRows=1)
            tbl.setStyle(
                TableStyle(
                    [
                        ("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#334155")),
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), TABLE_CELL_PADDING),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), TABLE_CELL_PADDING),
                        ("LEFTPADDING", (0, 0), (-1, -1), TABLE_CELL_PADDING),
                        ("RIGHTPADDING", (0, 0), (-1, -1), TABLE_CELL_PADDING),
                    ]
                )
            )
            story.append(Spacer(1, 4))
            if len(flow_rows) <= 10:
                story.append(KeepTogether([tbl]))
            else:
                story.append(tbl)
            story.append(Spacer(1, 6))

    doc.build(story, onFirstPage=_draw_header_footer, onLaterPages=_draw_header_footer)
    return buf.getvalue()


def build_workspace_assets(workspace_dir: Path) -> list[Path]:
    """Genera todos los binarios de un workspace desde su carpeta sources/."""
    sources_dir = workspace_dir / "sources"
    files_dir = workspace_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)

    # Limpiamos archivos viejos para no dejar huérfanos si cambia algún formato
    for existing in files_dir.iterdir():
        if existing.is_file():
            existing.unlink()

    generated: list[Path] = []
    for src_md in sorted(sources_dir.glob("*.md")):
        meta, body = parse_seed_source(src_md)
        slug = str(meta["slug"])
        title = str(meta["title"])
        fmt = str(meta["output_format"]).lower()

        if fmt == "pdf":
            data = render_pdf_bytes(title, body)
        elif fmt == "docx":
            data = render_docx_bytes(title, body)
        elif fmt == "md":
            data = render_md_bytes(src_md)
        elif fmt == "txt":
            data = render_txt_bytes(body)
        else:
            raise ValueError(f"Formato output_format='{fmt}' no soportado en {src_md}")

        out_path = files_dir / f"{slug}.{fmt}"
        out_path.write_bytes(data)
        generated.append(out_path)

    return generated


def build_all_seeds() -> list[Path]:
    """Construye los archivos de todos los workspaces semilla bajo seeds/."""
    all_files: list[Path] = []
    for ws_yaml in sorted(SEEDS_ROOT.glob("*/workspace.yaml")):
        all_files.extend(build_workspace_assets(ws_yaml.parent))
    return all_files


if __name__ == "__main__":
    built = build_all_seeds()
    print(f"Generados {len(built)} archivos semilla en seeds/*/files/.")
