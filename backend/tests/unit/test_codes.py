"""Tests unitarios para la extracción de códigos de negocio, formularios y artículos."""

from __future__ import annotations

from copiloto.ingestion.codes import extract_codes


def test_extract_codes_detects_all_target_patterns_in_order() -> None:
    """Detecta SKUs, formularios, procedimientos, prácticas y artículos únicos en orden."""
    sample = (
        "Para devolver ALM-ACE-0450 o LIM-LAV-2210 bajo PRO-LOG-014, completá FR-DEV-03 "
        "(o FA-07 si supera el tope). En clínica aplica CON-101 y Art. 4.2. "
        "Repetimos ALM-ACE-0450 y Artículo 5.3 para validar deduplicación."
    )

    codes = extract_codes(sample)

    assert codes == [
        "ALM-ACE-0450",
        "LIM-LAV-2210",
        "PRO-LOG-014",
        "FR-DEV-03",
        "FA-07",
        "CON-101",
        "ART-4.2",
        "ART-5.3",
    ]


def test_extract_codes_ignores_dates_amounts_and_cuits() -> None:
    """No debe confundir fechas ISO, montos monetarios ni CUITs con códigos internos."""
    noisy_text = (
        "Vigencia desde 2026-12-26 hasta 2027-03-15. "
        "Tope de aprobación: $500.000, bonificación ARS 24.500,50 o regalo de USD 50 (USD-50). "
        "Proveedor CUIT 30-71234567-9 y cliente 20-12345678-4."
    )

    assert extract_codes(noisy_text) == []
