"""Tool terminal `submit_final_answer`: valida las citas y arma la respuesta final."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, TypeAdapter

from copiloto.agent.grounding import GroundingValidator, keep_citations
from copiloto.agent.prompts import ABSTENTION_ANSWER
from copiloto.agent.tools.base import ToolContext, ToolResult
from copiloto.domain.models import SourceRef
from copiloto.services.sources import SourceResolver

MAX_REPAIRS = 1
MAX_QUOTE_CHARS = 300

_SOURCES = TypeAdapter(list[SourceRef])


def _trim_quote(value: Any) -> Any:
    """Recorta en vez de rechazar: una quote larga no justifica otra llamada al LLM."""
    return value[:MAX_QUOTE_CHARS] if isinstance(value, str) else value


class CitationArg(BaseModel):
    model_config = ConfigDict(extra="forbid")

    marker: int = Field(
        ..., ge=1, description="Número correlativo desde 1, usado en el texto como [n]"
    )
    chunk_id: int = Field(..., description="chunk_id devuelto en este turno")
    quote: Annotated[str | None, BeforeValidator(_trim_quote)] = Field(
        None,
        max_length=MAX_QUOTE_CHARS,
        description="Frase textual breve del fragmento que respalda la afirmación (máximo 300 "
        "caracteres)",
    )


class SubmitFinalAnswerArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(
        ...,
        min_length=1,
        max_length=6000,
        description="Markdown con marcadores [1], [2]… (el marker de cada cita, no el chunk_id)",
    )
    citations: list[CitationArg] = Field(default_factory=list, max_length=12)
    abstained: bool = Field(
        ..., description="true si la documentación no alcanza para responder la consulta"
    )
    abstention_reason: Literal["no_evidence", "out_of_scope", "ambiguous"] | None = None
    follow_up_questions: list[str] = Field(default_factory=list, max_length=3)


def _final_data(
    answer: str, sources: list[SourceRef], *, abstained: bool, follow_ups: list[str]
) -> dict[str, Any]:
    return {
        "answer": answer,
        "citations": _SOURCES.dump_python(sources, mode="json"),
        "abstained": abstained,
        "follow_up_questions": follow_ups,
    }


class SubmitFinalAnswerTool:
    """Acepta la respuesta solo si cada cita apunta a evidencia recuperada en el turno."""

    name = "submit_final_answer"
    description = (
        "Entrega la respuesta final y termina. Llamala sola, después de ver los resultados de las "
        "otras herramientas."
    )
    args_model = SubmitFinalAnswerArgs

    def __init__(self) -> None:
        self._validator = GroundingValidator()

    def status_label(self, args: SubmitFinalAnswerArgs) -> str:
        return "Redactando respuesta…"

    async def run(self, args: SubmitFinalAnswerArgs, ctx: ToolContext) -> ToolResult:
        report = self._validator.validate(args, ctx.turn)
        if not report.ok:
            return self._reject(report.problems, ctx)

        resolver = SourceResolver(ctx.chunks)
        answer, citations = report.answer, report.citations
        sources = await resolver.resolve(ctx.scope, citations)
        if len(sources) < len(citations):
            # Los permisos cambiaron durante el turno: esos chunks dejan de ser evidencia.
            visible = {s.chunk_id for s in sources}
            for citation in citations:
                if citation.chunk_id not in visible:
                    ctx.turn.retrieved.pop(citation.chunk_id, None)
            if not visible and not args.abstained:
                return self._reject(["las fuentes citadas ya no están disponibles"], ctx)
            answer, citations = keep_citations(answer, citations, visible)
            sources = await resolver.resolve(ctx.scope, citations)

        count = len(sources)
        return ToolResult(
            ok=True,
            data=_final_data(
                answer, sources, abstained=args.abstained, follow_ups=args.follow_up_questions
            ),
            summary=(
                "Sin evidencia suficiente para responder"
                if args.abstained
                else f"Respuesta con {count} {'cita' if count == 1 else 'citas'}"
            ),
            result_count=count,
            chunk_ids=[s.chunk_id for s in sources],
        )

    @staticmethod
    def _reject(problems: list[str], ctx: ToolContext) -> ToolResult:
        """Pide una reparación o, si ya se usó, cierra con una abstención determinista."""
        ctx.turn.repair_attempts += 1
        if ctx.turn.repair_attempts > MAX_REPAIRS:
            return ToolResult(
                ok=True,
                data=_final_data(ABSTENTION_ANSWER, [], abstained=True, follow_ups=[]),
                summary="Citas no verificables: se descartó la respuesta",
            )
        valid_ids = sorted(ctx.turn.retrieved)
        available = (
            f"chunk_id válidos en este turno: {valid_ids}."
            if valid_ids
            else "Todavía no recuperaste fragmentos: buscá primero."
        )
        return ToolResult(
            ok=False,
            error="invalid_citations",
            hint=f"{'; '.join(problems)}. {available} Corregí las citas o respondé con "
            "abstained=true.",
            summary="Citas inválidas: se pidió una corrección",
        )
