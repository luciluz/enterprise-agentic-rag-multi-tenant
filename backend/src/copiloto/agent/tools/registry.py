"""Registro de herramientas: declaraciones para Gemini y despacho que nunca lanza."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from google.genai import types
from pydantic import ValidationError

from copiloto.agent.tools.base import Tool, ToolContext, ToolResult
from copiloto.agent.tools.get_document_context import GetDocumentContextTool
from copiloto.agent.tools.list_documents import ListDocumentsTool
from copiloto.agent.tools.search_knowledge_base import SearchKnowledgeBaseTool
from copiloto.agent.tools.submit_final_answer import SubmitFinalAnswerTool

logger = logging.getLogger(__name__)


def _describe_errors(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in err['loc']) or 'args'}: {err['msg']}"
        for err in exc.errors(include_url=False, include_input=False, include_context=False)
    )


class ToolRegistry:
    """Conjunto inmutable de herramientas disponibles para el agente."""

    def __init__(self, tools: Sequence[Tool[Any]]) -> None:
        self._tools = {tool.name: tool for tool in tools}

    @classmethod
    def default(cls) -> ToolRegistry:
        """Registro con las cuatro herramientas del copiloto."""
        return cls(
            [
                ListDocumentsTool(),
                SearchKnowledgeBaseTool(),
                GetDocumentContextTool(),
                SubmitFinalAnswerTool(),
            ]
        )

    def declarations(self) -> list[types.FunctionDeclaration]:
        """Declaraciones de función con el JSON Schema de cada modelo de argumentos."""
        return [
            types.FunctionDeclaration(
                name=tool.name,
                description=tool.description,
                parameters_json_schema=tool.args_model.model_json_schema(),
            )
            for tool in self._tools.values()
        ]

    def status_label(self, call: types.FunctionCall) -> str:
        """Etiqueta para la UI; genérica si la llamada no es válida."""
        tool = self._tools.get(call.name or "")
        if tool is not None:
            try:
                return tool.status_label(tool.args_model.model_validate(call.args or {}))
            except ValidationError:
                pass
        return "Preparando consulta…"

    async def dispatch(self, call: types.FunctionCall, ctx: ToolContext) -> ToolResult:
        """Valida y ejecuta una llamada; todo fallo vuelve como `ToolResult(ok=False)`."""
        tool = self._tools.get(call.name or "")
        if tool is None:
            return ToolResult(
                ok=False,
                error="invalid_arguments",
                hint=f"Herramienta inexistente. Disponibles: {', '.join(self._tools)}.",
                summary="Herramienta inexistente",
            )
        try:
            args = tool.args_model.model_validate(call.args or {})
        except ValidationError as exc:
            return ToolResult(
                ok=False,
                error="invalid_arguments",
                hint=f"Corregí los argumentos y volvé a llamar. {_describe_errors(exc)}",
                summary="Argumentos inválidos",
            )
        try:
            return await tool.run(args, ctx)
        except Exception:
            logger.exception("Falló la herramienta %s", tool.name)
            return ToolResult(
                ok=False,
                error="internal_error",
                hint="La herramienta falló. Probá otra vía o respondé con lo que ya tengas.",
                summary="Error interno de la herramienta",
            )
