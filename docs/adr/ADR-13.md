# ADR-13: Conversaciones atadas a la empresa y al rol

**Estado:** aceptada (2026-12-26)

## Contexto

Si una conversación sobreviviera al cambio de rol, las respuestas anteriores llegarían al modelo y al usuario aunque el rol nuevo no pudiera ver esos documentos.

## Decisión

Guardar cada conversación con su `(workspace_id, role_key)`, protegida por RLS. Cambiar de rol muestra otro historial.

## Consecuencias

- El historial no puede filtrar información entre roles.
- Una persona con dos roles ve dos historiales.
- Quitarle un documento a un rol no reescribe sus conversaciones anteriores, que conservan las respuestas y citas ya mostradas.
