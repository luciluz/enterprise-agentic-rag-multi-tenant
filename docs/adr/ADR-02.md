# ADR-02: Function calling obligatorio y tool terminal `submit_final_answer`

**Estado:** aceptada (2026-12-26)

## Contexto

Una respuesta en texto libre obliga a extraer las citas y la abstención con heurísticas.

## Decisión

Usar `mode=ANY`, de modo que el modelo siempre llame a una tool, y cerrar el turno con `submit_final_answer(answer, citations, abstained, …)`. En el último paso, o ante llamadas repetidas, solo se permite esa tool.

## Consecuencias

- La respuesta llega estructurada y se valida con Pydantic y con el `GroundingValidator` antes de mostrarse.
- El turno siempre termina: con una respuesta, con una abstención o con un error explícito.
- El texto no se puede transmitir token a token (ver [ADR-12](ADR-12.md)).
- Hasta un saludo cuesta una llamada a una tool.
