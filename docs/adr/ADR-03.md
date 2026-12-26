# ADR-03: PostgreSQL 16 + pgvector como única base de datos

**Estado:** aceptada (2026-12-26)

## Contexto

El sistema necesita datos relacionales, vectores, búsqueda de texto y permisos. Una base vectorial aparte obliga a duplicar los permisos y a sincronizar los borrados.

## Decisión

Guardar todo en PostgreSQL 16 con `pgvector`, y descartar Qdrant y Chroma.

## Consecuencias

- Los permisos se aplican con el mismo mecanismo a los documentos, los fragmentos y las conversaciones.
- Reindexar un documento reemplaza sus fragmentos en una sola transacción, y borrarlo los elimina en cascada.
- Hay un solo servicio para operar y respaldar.
- Con millones de vectores habría que revisar el particionado y los índices. La demo tiene 283 fragmentos, así que ese escenario no está medido.
