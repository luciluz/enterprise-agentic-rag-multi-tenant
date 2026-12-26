# ADR-15: Source Inspector sobre el texto extraído

**Estado:** aceptada (2026-12-26)

## Contexto

Verificar una cita tiene que llevar un clic. Resaltar sobre el PDF original exige `pdf.js` y guardar coordenadas, y no sirve para DOCX, MD ni TXT.

## Decisión

Mostrar el texto extraído con el fragmento citado resaltado, y la frase exacta si se pudo verificar, junto con un botón para abrir el original.

## Consecuencias

- Funciona igual para los cuatro formatos.
- Muestra lo mismo que leyó el modelo, incluidos los errores de extracción.
- No se ve el diseño original en el panel: hay que abrir el archivo (los DOCX se descargan).
