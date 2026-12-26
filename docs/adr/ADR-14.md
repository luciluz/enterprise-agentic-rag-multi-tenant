# ADR-14: Métricas de evaluación deterministas

**Estado:** aceptada (2026-12-26)

## Contexto

Usar un LLM como juez consume cuota, varía entre corridas y no sirve para certificar que no hubo fugas.

## Decisión

Evaluar con anclas de texto en los documentos, expresiones regulares sobre la respuesta y *canary tokens* en los documentos confidenciales. Una sola violación de permisos hace fallar el comando.

## Consecuencias

- Las mismas respuestas dan siempre las mismas métricas, y cada fallo se puede auditar.
- Los permisos se comprueban contra la base como `app_owner`, por fuera de RLS.
- No se miden la redacción ni la utilidad. En `dist-cross-001`, por ejemplo, la respuesta trae todos los hechos exigidos, pero suma un cargo que la pregunta no permite afirmar.
- Una cita válida que el caso no previó cuenta como error. El modelo sigue siendo no determinista: los resultados cambian entre corridas.
