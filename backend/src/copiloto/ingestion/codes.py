"""Extracción determinista de códigos de negocio (SKUs, procedimientos, formularios y artículos)."""

from __future__ import annotations

import re

# Un único patrón combinado de izquierda a derecha garantiza orden exacto de aparición
# y evita que códigos compuestos como PRO-LOG-014 se partan en sub-matches como LOG-014.
_COMBINED_CODE_RE = re.compile(
    r"""
    (?<![A-Za-z0-9-])
    (?:
        # 1) SKUs, procedimientos y formularios de 3 segmentos (ALM-ACE-0450, PRO-LOG-014)
        (?P<code3>[A-Z]{2,4}-[A-Z]{2,4}-\d{2,4}(?:-[A-Z0-9]{1,3})?)
        |
        # 2) Formularios y prácticas de 2 segmentos (ej. FA-07, CON-101, ECO-210, CC-02)
        (?P<code2>[A-Z]{2,4}-\d{2,4})
        |
        # 3) Referencias a artículos normativos (ej. Art. 4.2, Artículo 5.3, ART-4.2) -> ART-4.2
        (?:[Aa]rt(?:[íi]culo\.?|\.)|[Aa][Rr][Tt]-)\s*(?P<art>\d+(?:\.\d+)*)
    )
    (?![A-Za-z0-9-])
    """,
    re.VERBOSE,
)

# Monedas frecuentes por si aparecen con guion accidental (USD-50), para no tratarlas como código.
_IGNORED_PREFIXES = frozenset({"USD", "ARS", "EUR", "CUIT", "CUIL", "IVA"})


def extract_codes(text: str) -> list[str]:
    """Extrae códigos únicos en orden de aparición sin capturar fechas, montos ni CUITs."""
    seen: set[str] = set()
    ordered: list[str] = []

    for match in _COMBINED_CODE_RE.finditer(text):
        code3 = match.group("code3")
        code2 = match.group("code2")
        art = match.group("art")

        if code3 is not None:
            prefix = code3.split("-", 1)[0]
            if prefix in _IGNORED_PREFIXES:
                continue
            normalized = code3
        elif code2 is not None:
            prefix = code2.split("-", 1)[0]
            if prefix in _IGNORED_PREFIXES:
                continue
            normalized = code2
        elif art is not None:
            normalized = f"ART-{art}"
        else:
            continue

        if normalized not in seen:
            seen.add(normalized)
            ordered.append(normalized)

    return ordered
