# ADR-05: Búsqueda híbrida fusionada con RRF en Python

**Estado:** aceptada (2026-12-26)

## Contexto

La búsqueda vectorial entiende paráfrasis, pero puede fallar con términos exactos. La léxica hace lo contrario. Sus puntajes no son comparables entre sí.

## Decisión

Consultar tres canales en un solo viaje a la base (vectorial con coseno, FTS y coincidencia exacta de códigos) y fusionar sus posiciones con *Reciprocal Rank Fusion* (`k=60`) en una función pura de Python.

## Consecuencias

- No hay que calibrar puntajes, y la fusión se prueba sin base de datos.
- En la ablación sobre 27 casos, el híbrido llega a 1,00 de Hit Rate@6 y 0,97 de Recall@6, contra 0,96 y 0,92 del canal vectorial solo.
- La diferencia equivale a un caso en Hit Rate: apoya la decisión, pero la muestra es chica.
- El canal de códigos solo aporta si la consulta contiene uno.
