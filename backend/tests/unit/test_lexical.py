"""Tests unitarios para build_tsquery: stopwords, tildes, sanitización y códigos."""

from __future__ import annotations

from copiloto.retrieval.lexical import build_tsquery


def test_build_tsquery_removes_stopwords_and_strips_accents() -> None:
    """Elimina stopwords en español (con o sin tilde) y normaliza acentos."""
    tsq = build_tsquery("¿Cuál es el límite de crédito para un cliente con mora?")
    assert tsq == "limite | credito | cliente | mora"


def test_build_tsquery_sanitizes_all_tsquery_operators() -> None:
    """Elimina caracteres especiales de sintaxis tsquery (&, |, !, (), :, *, ', <, >)."""
    malicious = "crédito & !bloqueo | (dirección:*) <-> 'secreto' <2>"
    tsq = build_tsquery(malicious)
    assert tsq == "credito | bloqueo | direccion | secreto | 2"
    for forbidden in ("&", "!", "(", ")", ":", "*", "'", "<", ">"):
        assert forbidden not in (tsq or "")


def test_build_tsquery_returns_none_when_no_terms_remain() -> None:
    """Devuelve None ante cadenas vacías, solo operadores o solo stopwords."""
    assert build_tsquery("") is None
    assert build_tsquery("   & | ! () : * ' <>   ") is None
    assert build_tsquery("¿Qué es lo que hay en la de el para un?") is None


def test_build_tsquery_preserves_hyphenated_codes_as_tokens() -> None:
    """Conserva códigos con guiones internos como tokens íntegros en minúsculas."""
    tsq = build_tsquery("Precio de LIM-LAV-2210 y devolución de ALM-ACE-0450 con FA-07")
    assert tsq == "precio | lim-lav-2210 | devolucion | alm-ace-0450 | fa-07"
