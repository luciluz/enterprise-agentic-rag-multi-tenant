"""Construcción y sanitización de consultas FTS (tsquery) en español sin operadores de usuario."""

from __future__ import annotations

import re
import unicodedata

# Stopwords en español normalizadas sin tildes (cubre variantes con y sin acento tras normalizar).
SPANISH_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "acerca",
        "ademas",
        "ahi",
        "ahora",
        "al",
        "algo",
        "algun",
        "alguna",
        "algunas",
        "alguno",
        "algunos",
        "alla",
        "alli",
        "ambos",
        "ante",
        "antes",
        "aquel",
        "aquella",
        "aquellas",
        "aquello",
        "aquellos",
        "aqui",
        "asi",
        "aun",
        "aunque",
        "bajo",
        "bastante",
        "bien",
        "cada",
        "casi",
        "como",
        "con",
        "contra",
        "cual",
        "cuales",
        "cualquier",
        "cuando",
        "cuanta",
        "cuantas",
        "cuanto",
        "cuantos",
        "de",
        "debe",
        "deben",
        "debo",
        "del",
        "demas",
        "desde",
        "donde",
        "dos",
        "durante",
        "e",
        "el",
        "ella",
        "ellas",
        "ello",
        "ellos",
        "en",
        "entre",
        "era",
        "eran",
        "es",
        "esa",
        "esas",
        "ese",
        "eso",
        "esos",
        "esta",
        "estaba",
        "estado",
        "estan",
        "estar",
        "estas",
        "este",
        "esto",
        "estos",
        "estoy",
        "fue",
        "fueron",
        "ha",
        "hace",
        "hacen",
        "hacer",
        "hacia",
        "han",
        "hasta",
        "hay",
        "la",
        "las",
        "le",
        "les",
        "lo",
        "los",
        "mas",
        "me",
        "mediante",
        "mi",
        "mis",
        "misma",
        "mismo",
        "muy",
        "nada",
        "ni",
        "ningun",
        "ninguna",
        "ninguno",
        "no",
        "nos",
        "nosotros",
        "nuestra",
        "nuestras",
        "nuestro",
        "nuestros",
        "o",
        "otra",
        "otras",
        "otro",
        "otros",
        "para",
        "pero",
        "poco",
        "por",
        "porque",
        "puede",
        "pueden",
        "puedo",
        "que",
        "quien",
        "quienes",
        "se",
        "sea",
        "segun",
        "ser",
        "si",
        "sido",
        "sin",
        "sobre",
        "solo",
        "son",
        "soy",
        "su",
        "sus",
        "tal",
        "tambien",
        "tanto",
        "te",
        "tener",
        "tengo",
        "tiene",
        "tienen",
        "toda",
        "todas",
        "todo",
        "todos",
        "tu",
        "tus",
        "u",
        "un",
        "una",
        "unas",
        "uno",
        "unos",
        "usted",
        "ustedes",
        "va",
        "van",
        "ya",
        "y",
        "yo",
    }
)

# Acepta palabras alfanuméricas y conserva códigos con guiones internos (ej. alm-ace-0450, fa-07).
# Nunca admite operadores tsquery (&, |, !, :, *, (, ), ', <, >) ni guiones sueltos al borde.
_SAFE_TOKEN_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _strip_accents_lower(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def fold_text(text: str) -> str:
    """Forma canónica para comparar textos: minúsculas, sin tildes y con espacios colapsados."""
    return " ".join(_strip_accents_lower(text).split())


def build_tsquery(
    text: str,
    stopwords: frozenset[str] = SPANISH_STOPWORDS,
) -> str | None:
    """Construye una expresión tsquery OR segura sin tildes ni stopwords, o None si queda vacía."""
    if not text or not text.strip():
        return None

    normalized = _strip_accents_lower(text)
    normalized_stopwords = {_strip_accents_lower(sw) for sw in stopwords}

    terms: list[str] = []
    seen: set[str] = set()

    for match in _SAFE_TOKEN_RE.finditer(normalized):
        token = match.group(0)
        if token in normalized_stopwords:
            continue
        if token not in seen:
            seen.add(token)
            terms.append(token)

    if not terms:
        return None

    return " | ".join(terms)
