# ADR-08: Identificadores `BIGINT` para los fragmentos

**Estado:** aceptada (2026-12-26)

## Contexto

El modelo tiene que copiar el identificador de cada fragmento que cita. Un UUID consume muchos tokens y es fácil de transcribir mal.

## Decisión

Usar `BIGINT` autoincremental para los fragmentos y UUID para workspaces, documentos y conversaciones.

## Consecuencias

- Las citas son más cortas y más fáciles de copiar para el modelo.
- Los identificadores se pueden adivinar, pero eso no da acceso: RLS oculta los ajenos y el validador solo acepta los recuperados en el turno.
- Reindexar un documento cambia los identificadores de sus fragmentos. Por eso los evals usan anclas de texto.
