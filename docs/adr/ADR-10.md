# ADR-10: Migraciones en SQL plano

**Estado:** aceptada (2026-12-26)

## Contexto

El esquema depende de RLS, triggers, columnas generadas e índices HNSW. No hay ORM, así que Alembic no podría autogenerar nada de eso.

## Decisión

Escribir archivos `.sql` numerados y aplicarlos con un runner propio que registra la versión y el checksum en `schema_migrations`.

## Consecuencias

- El SQL que se revisa es el que se ejecuta.
- Editar una migración ya aplicada hace fallar el arranque.
- No hay *downgrade*: se corrige con una migración nueva.
- El contenedor del API migra al arrancar. Con varias réplicas habría que mover ese paso a un job aparte, porque el runner no toma un lock.
