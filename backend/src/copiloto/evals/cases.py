"""Esquema y carga de los casos de evaluación (evals/cases/*.yaml)."""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from copiloto.domain.errors import EvalConfigError


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Anchor(_Strict):
    """Documento esperado y texto literal que debe contener uno de sus chunks."""

    doc: str
    contains: str = Field(min_length=1)

    def matches(self, document_slug: str, content: str) -> bool:
        """Compara sin distinguir mayúsculas ni diferencias de espacios."""
        return document_slug == self.doc and _normalize(self.contains) in _normalize(content)


class Turn(_Strict):
    """Pregunta del usuario dentro de un caso."""

    question: str = Field(min_length=1)


class Expectation(_Strict):
    """Resultado esperado; en los casos multi-turno se evalúa sobre el último turno."""

    answerable: bool
    sources: list[Anchor] = Field(default_factory=list)
    # Fragmentos que también respaldan la respuesta: valen como cita, no cuentan en el recall.
    supporting: list[Anchor] = Field(default_factory=list)
    answer_must_include: list[str] = Field(default_factory=list)
    forbidden_docs: list[str] = Field(default_factory=list)
    forbidden_strings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.answerable != bool(self.sources):
            raise ValueError("un caso lleva sources si y solo si es answerable")
        if self.supporting and not self.answerable:
            raise ValueError("supporting solo aplica a casos answerable")
        for pattern in self.answer_must_include:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"regex inválida '{pattern}': {exc}") from exc
        return self


class EvalCase(_Strict):
    """Caso de evaluación ejecutado con un rol concreto de un workspace."""

    id: str
    workspace: str
    role: str
    tags: list[str] = Field(min_length=1)
    turns: list[Turn] = Field(min_length=1)
    expect: Expectation


_CASES = TypeAdapter(list[EvalCase])


def select_cases(
    cases: Sequence[EvalCase],
    *,
    ids: Collection[str] = (),
    tags: Collection[str] = (),
    workspace: str | None = None,
    limit: int | None = None,
) -> list[EvalCase]:
    """Filtra los casos; con varias tags alcanza con que tenga una."""
    unknown = sorted(set(ids) - {c.id for c in cases})
    if unknown:
        raise EvalConfigError(f"Ids de casos inexistentes: {', '.join(unknown)}")
    selected = [
        c
        for c in cases
        if (not ids or c.id in ids)
        and (not tags or set(tags) & set(c.tags))
        and (workspace is None or c.workspace == workspace)
    ][:limit]
    if not selected:
        raise EvalConfigError("Ningún caso coincide con los filtros.")
    return selected


def _normalize(text: str) -> str:
    return " ".join(text.split()).casefold()


def load_cases(cases_dir: Path) -> list[EvalCase]:
    """Carga todos los YAML del directorio y verifica que los ids sean únicos."""
    cases: list[EvalCase] = []
    for path in sorted(cases_dir.glob("*.yaml")):
        try:
            cases.extend(_CASES.validate_python(yaml.safe_load(path.read_text(encoding="utf-8"))))
        except (yaml.YAMLError, ValidationError) as exc:
            raise EvalConfigError(f"Casos inválidos en {path}: {exc}") from exc
    if not cases:
        raise EvalConfigError(f"No hay casos de evaluación en {cases_dir}")
    ids = [c.id for c in cases]
    repeated = sorted({i for i in ids if ids.count(i) > 1})
    if repeated:
        raise EvalConfigError(f"Ids de casos repetidos: {', '.join(repeated)}")
    return cases
