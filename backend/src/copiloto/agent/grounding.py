"""Validación determinista de citas: solo vale la evidencia recuperada en el mismo turno."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from rapidfuzz import fuzz

from copiloto.agent.state import TurnState
from copiloto.retrieval.lexical import fold_text

if TYPE_CHECKING:
    from copiloto.agent.tools.submit_final_answer import CitationArg, SubmitFinalAnswerArgs

QUOTE_MIN_RATIO = 90.0

# [1], y también [1, 2]. Se excluyen los links Markdown.
_MARKER_RE = re.compile(r"([ \t]*)\[(\d+(?:\s*,\s*\d+)*)\](?!\()")
_MAX_MARKER_DIGITS = 3  # un número más largo sin cita, como "[2026]", es texto y se conserva
_NUMBER_RE = re.compile(r"\d+")
_MARKDOWN_NOISE_RE = re.compile(r"[*`|]+|-{3,}")


@dataclass(frozen=True, slots=True)
class VerifiedCitation:
    """Cita cuyo chunk pertenece al turno; `marker` coincide con el texto renumerado."""

    marker: int
    chunk_id: int
    quote: str | None
    quote_verified: bool


@dataclass(frozen=True, slots=True)
class GroundingReport:
    """Resultado de validar una respuesta propuesta por el modelo."""

    ok: bool
    answer: str
    citations: list[VerifiedCitation]
    problems: list[str]


def renumber_markers(answer: str, chosen: Mapping[int, Sequence[int]]) -> tuple[str, list[int]]:
    """Renumera los marcadores 1..n por orden de aparición.

    `chosen` asocia cada marcador original con los índices de sus citas. Los marcadores que no
    están en `chosen` se borran del texto. Devuelve el texto y los índices en su nuevo orden.
    """
    order: list[int] = []

    def _replace(match: re.Match[str]) -> str:
        numbers: list[int] = []
        for raw in match.group(2).split(","):
            for index in chosen.get(int(raw), ()):
                if index not in order:
                    order.append(index)
                numbers.append(order.index(index) + 1)
        if not numbers:
            is_text = any(len(n) > _MAX_MARKER_DIGITS for n in _NUMBER_RE.findall(match.group(2)))
            return match.group(0) if is_text else ""
        return match.group(1) + "".join(f"[{n}]" for n in numbers)

    return _MARKER_RE.sub(_replace, answer).strip(), order


def keep_citations(
    answer: str, citations: Sequence[VerifiedCitation], visible_ids: set[int]
) -> tuple[str, list[VerifiedCitation]]:
    """Descarta las citas cuyo chunk dejó de ser visible y vuelve a numerar el resto."""
    chosen = {c.marker: [i] for i, c in enumerate(citations) if c.chunk_id in visible_ids}
    text, order = renumber_markers(answer, chosen)
    return text, [_with_marker(citations[i], n) for n, i in enumerate(order, start=1)]


def _with_marker(citation: VerifiedCitation, marker: int) -> VerifiedCitation:
    return VerifiedCitation(
        marker=marker,
        chunk_id=citation.chunk_id,
        quote=citation.quote,
        quote_verified=citation.quote_verified,
    )


def _comparable(text: str) -> str:
    return fold_text(_MARKDOWN_NOISE_RE.sub(" ", text))


def verify_quote(quote: str, content: str) -> bool:
    """Compara la frase con el fragmento tolerando diferencias menores de transcripción.

    Los números deben coincidir exactamente: en una frase larga, cambiar "48 h" por "24 h" apenas
    baja la similitud. Una frase más larga que el fragmento tampoco puede ser textual.
    """
    needle, haystack = _comparable(quote), _comparable(content)
    if not needle or len(needle) > len(haystack):
        return False
    if not set(_NUMBER_RE.findall(needle)) <= set(_NUMBER_RE.findall(haystack)):
        return False
    return fuzz.partial_ratio(needle, haystack) >= QUOTE_MIN_RATIO


class GroundingValidator:
    """Decide si una respuesta propuesta está respaldada por la evidencia del turno.

    - Cada cita apunta a un fragmento recuperado en este turno.
    - Se descartan los marcadores sin cita y las citas sin marcador, y se renumera.
    - Una respuesta que no es abstención necesita al menos una cita válida.
    - Una frase textual que no coincide con el fragmento se descarta, pero la cita se conserva.
    """

    def validate(self, args: SubmitFinalAnswerArgs, turn: TurnState) -> GroundingReport:
        """Verifica las citas contra `turn.retrieved` y normaliza los marcadores."""
        problems: list[str] = []

        unknown = sorted({c.chunk_id for c in args.citations} - turn.retrieved.keys())
        if unknown:
            problems.append(f"chunk_id no recuperados en este turno: {unknown}")

        by_marker: dict[int, list[int]] = {}
        by_chunk: dict[int, list[int]] = {}
        for index, citation in enumerate(args.citations):
            if citation.chunk_id in turn.retrieved:
                by_marker.setdefault(citation.marker, []).append(index)
                by_chunk.setdefault(citation.chunk_id, [index])

        # Los modelos chicos a veces escriben [chunk_id] en vez de [marker]. Se acepta si ese chunk
        # está entre las citas declaradas; ante una coincidencia, gana el marcador.
        answer, order = renumber_markers(args.answer, by_chunk | by_marker)
        citations = [
            self._verify(args.citations[index], marker, turn)
            for marker, index in enumerate(order, start=1)
        ]

        if not answer:
            problems.append("la respuesta no tiene texto")
        if not args.abstained and not citations:
            problems.append(
                "el texto no referencia ninguna cita: escribí [1], [2]… con el marker de citations"
            )

        return GroundingReport(
            ok=not problems, answer=answer, citations=citations, problems=problems
        )

    @staticmethod
    def _verify(citation: CitationArg, marker: int, turn: TurnState) -> VerifiedCitation:
        quote = citation.quote
        verified = quote is not None and verify_quote(
            quote, turn.retrieved[citation.chunk_id].content
        )
        return VerifiedCitation(
            marker=marker,
            chunk_id=citation.chunk_id,
            quote=quote if verified else None,
            quote_verified=verified,
        )
