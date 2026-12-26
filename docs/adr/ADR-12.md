# ADR-12: SSE por `POST` con eventos del agente

**Estado:** aceptada (2026-12-26)

## Contexto

Un turno tarda varios segundos y el usuario necesita ver qué está pasando. `EventSource` solo permite `GET` y no envía headers propios.

## Decisión

Responder el `POST` del mensaje con `text/event-stream` y leerlo con `fetch` y `ReadableStream`. Se transmiten los pasos, las tools, los reintentos y la respuesta final completa, que la UI revela de forma progresiva.

## Consecuencias

- La actividad visible es la real, no una animación.
- La respuesta se muestra después de validar las citas, nunca antes.
- No hay streaming token a token: el texto aparece todo junto al final.
- Los proxies no deben acumular la respuesta: nginx usa `proxy_buffering off`, y un *heartbeat* cada 15 s mantiene viva la conexión.
