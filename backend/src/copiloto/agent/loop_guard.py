"""Detección de llamadas repetidas dentro de un turno."""

from __future__ import annotations

import json

from google.genai import types

from copiloto.agent.state import TurnState
from copiloto.retrieval.lexical import fold_text

MAX_DUPLICATES = 2


def call_signature(call: types.FunctionCall) -> str:
    """Firma canónica: nombre + JSON de los args con claves ordenadas y la query normalizada."""
    args = dict(call.args or {})
    if isinstance(args.get("query"), str):
        args["query"] = fold_text(args["query"])
    return f"{call.name}:{json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)}"


class LoopGuard:
    """Evita que el modelo gaste presupuesto repitiendo la misma llamada."""

    def __init__(self, turn: TurnState) -> None:
        self._turn = turn

    def is_duplicate(self, call: types.FunctionCall) -> bool:
        """Registra la llamada e indica si ya se había hecho en este turno."""
        signature = call_signature(call)
        self._turn.seen_signatures[signature] += 1
        if self._turn.seen_signatures[signature] == 1:
            return False
        self._turn.duplicate_count += 1
        return True

    @property
    def must_finish(self) -> bool:
        """Con demasiadas repeticiones, el próximo paso solo admite la respuesta final."""
        return self._turn.duplicate_count >= MAX_DUPLICATES
