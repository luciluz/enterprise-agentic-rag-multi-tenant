# ADR-01: Loop agéntico manual sobre `google-genai`

**Estado:** aceptada (2026-12-26)

## Contexto

El agente necesita varias búsquedas por pregunta, un presupuesto por turno, trazas y validaciones propias. LangChain, LlamaIndex y el *automatic function calling* del SDK resuelven el loop, pero esconden justo esas partes.

## Decisión

Escribir el loop a mano en `agent/runner.py`, con `AutomaticFunctionCallingConfig(disable=True)`. El modelo queda detrás del protocolo `LLMClient`, y el `Content` que devuelve se reenvía tal cual para conservar las *thought signatures*.

## Consecuencias

- Los límites de pasos, de llamadas por paso y de tiempo, el control de llamadas repetidas y la reparación de citas son código propio, con tests offline sobre `FakeLLM`.
- Cada evento del loop sale por SSE y queda en la traza.
- Hay que mantener a mano los detalles del protocolo de Gemini, como responder todas las `function_call` de un mismo `Content`.
- Cambiar de proveedor obliga a reescribir el cliente y también los tipos: el loop usa los `Content` y `Part` de `google-genai`.
