# ADR-06: Configuración de texto propia `es_unaccent` y canal de códigos

**Estado:** aceptada (2026-12-26)

## Contexto

Los usuarios escriben «credito» sin tilde y también códigos como `ALM-ACE-0450`. El stemming en español ayuda con lo primero y puede romper lo segundo.

## Decisión

Crear la configuración FTS `es_unaccent` (español más `unaccent`), indexar los códigos con `simple` y guardarlos además en una columna `codes`, extraídos con la misma regex en la ingesta y en la consulta.

## Consecuencias

- Las búsquedas toleran la falta de tildes, y los códigos se encuentran tal como se escriben.
- Un formato de código nuevo exige ampliar la regex y reindexar.
- La configuración está pensada para español: otro idioma necesita la suya.
