# ADR-04: Embeddings de 768 dimensiones con normalización L2

**Estado:** aceptada (2026-12-26)

## Contexto

`gemini-embedding-001` devuelve 3072 dimensiones por defecto, y el índice HNSW de `pgvector` admite hasta 2000 para el tipo `vector`.

## Decisión

Pedir `output_dimensionality=768` y normalizar cada vector en el backend, porque Gemini solo entrega normalizados los de 3072.

## Consecuencias

- Se puede usar HNSW, y cada vector ocupa la cuarta parte.
- El modelo se entrenó para truncarse (*Matryoshka*), así que se espera una pérdida chica de calidad. No la medimos contra 3072.
- Cambiar el modelo o la dimensión exige reindexar todo. El cache de embeddings evita volver a pagar por textos repetidos.
