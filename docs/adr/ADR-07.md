# ADR-07: Row Level Security con contexto por transacción

**Estado:** aceptada (2026-12-26)

## Contexto

El filtro por empresa y rol en cada consulta alcanza hasta que alguien lo olvida. En un sistema multi-tenant, ese error expone datos de otra empresa.

## Decisión

Mantener el `WHERE` explícito en los repositorios y agregar políticas RLS que leen `app.workspace_id` y `app.role`, definidos con `set_config(..., true)` en cada transacción. La aplicación usa roles de base separados: `app_owner` (migraciones), `app_api` y `app_worker`.

## Consecuencias

- Sin contexto, las políticas devuelven cero filas. Un test ejecuta SQL sin `WHERE` y comprueba que RLS igual filtra.
- El contexto termina con la transacción, así que no se filtra entre conexiones del pool.
- `app_worker` ve todos los roles de una empresa, porque tiene que indexar todos sus documentos.
- El API y el worker comparten proceso y, por lo tanto, credenciales: RLS protege de errores en las consultas, no de un proceso comprometido.
