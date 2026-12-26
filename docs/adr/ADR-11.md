# ADR-11: Extracción de PDF con `pdfplumber`

**Estado:** aceptada (2026-12-26)

## Contexto

PyMuPDF es más rápido, pero su licencia AGPL condiciona un repositorio público que otros podrían reutilizar.

## Decisión

Usar `pdfplumber` (MIT), que además extrae tablas.

## Consecuencias

- La licencia no impone condiciones sobre el resto del código.
- Las tablas con bordes se convierten a Markdown y, si entran en un fragmento, no se cortan.
- Los PDF escaneados no se pueden indexar, porque no hay OCR.
- Los títulos se detectan por tamaño de fuente, así que un diseño muy irregular puede confundir al parser.
