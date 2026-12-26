# ADR-09: Cola de ingesta en PostgreSQL

**Estado:** aceptada (2026-12-26)

## Contexto

Indexar un documento tarda varios segundos y puede fallar por cuota. No puede ocurrir dentro del request, y Celery con Redis suma dos servicios para poco volumen.

## Decisión

Guardar los trabajos en `ingestion_jobs` y tomarlos con `FOR UPDATE SKIP LOCKED` desde un worker `asyncio` que corre en el proceso del API.

## Consecuencias

- El documento y su trabajo se crean en la misma transacción.
- Hay reintentos con espera creciente, y el estado se ve en la UI.
- Varios workers pueden convivir: `make demo` carga los seeds con uno propio mientras corre el del API.
- Si el proceso muere de golpe (`SIGKILL`), el trabajo en curso queda en `running` y hay que reindexar el documento. Un apagado normal lo devuelve a la cola.
