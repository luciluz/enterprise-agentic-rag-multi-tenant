# Copiloto Interno — Enterprise Agentic RAG Multi-Tenant

## TL;DR in English

**Copiloto Interno** is a multi-tenant Enterprise Agentic RAG system built **without LLM frameworks** (hand-rolled agentic tool-calling loop over `google-genai`, hybrid retrieval with RRF in Python, and PostgreSQL 16 + `pgvector`).
- **Defense-in-depth multi-tenant & RBAC security:** enforced in SQL and PostgreSQL **Row Level Security (RLS)** with least-privilege DB roles (`app_owner`, `app_api`, `app_worker`) — never delegated to prompts.
- **Verifiable citations:** every factual claim maps to chunks retrieved in the active turn, validated deterministically by the backend.
- **Stack:** Python 3.12 · FastAPI · PostgreSQL 16 (`pgvector`, FTS `es_unaccent`) · Gemini 3.5 Flash / Embedding 001 · React + TypeScript + Vite (shell and knowledge base ready; chat UI upcoming).
- **Quickstart (Phase 8):** `cp .env.example .env` (set `GEMINI_API_KEY`), then `make setup && make db-up && make migrate && make seed && make dev-api`, then `make dev-web` in another terminal (http://localhost:5173).

---

## Descripción

Copiloto Interno permite a empleados consultar manuales, políticas, contratos y procedimientos internos en lenguaje natural, garantizando aislamiento estricto por empresa (*workspace*) y control de acceso por rol (**RBAC**) desde la base de datos.

> **Advertencia de privacidad:** Este proyecto está diseñado para ejecutarse localmente contra el **Free Tier de Gemini API**, donde Google puede utilizar los datos enviados para mejorar sus productos. Todos los datos incluidos son 100% ficticios. **No subas documentos reales ni confidenciales.**

## Requisitos previos

- Linux / macOS con **Docker** y **Docker Compose v2**
- **Python 3.12** y [`uv`](https://docs.astral.sh/uv/)
- **GNU Make**
- **Node.js** 20.19+ o 22.12+ (con npm)

## Inicio rápido (Fase 8)

1. Copiá las variables de entorno de ejemplo:
   ```bash
   cp .env.example .env
   ```
2. Instalá las dependencias del backend y del frontend:
   ```bash
   make setup
   ```
3. Levantá PostgreSQL 16 + `pgvector` y aplicá las migraciones SQL:
   ```bash
   make db-up && make migrate
   ```
4. Completá `GEMINI_API_KEY` en `.env` y cargá los dos workspaces demo (la primera vez tarda unos minutos por el límite del Free Tier; después usa el cache):
   ```bash
   make seed
   ```
5. Iniciá el servidor FastAPI en modo desarrollo:
   ```bash
   make dev-api
   ```
6. Verificá el estado del servicio:
   ```bash
   curl http://localhost:8000/api/health
   ```

7. Consultá al agente desde la terminal (requiere el paso 4):
   ```bash
   cd backend && uv run copiloto ask distribuidora-sur --role vendedor "¿Cuál es la hora de corte en Z5?"
   ```
   Con `--trace` muestra tokens, argumentos y chunks de cada paso; con `--model` cambia el modelo. Varias preguntas seguidas forman una misma conversación.

8. O por HTTP, con la respuesta en streaming (SSE). La documentación interactiva de la API está en `http://localhost:8000/docs`:
   ```bash
   API=http://localhost:8000/api/workspaces
   WS=$(curl -s $API | python3 -c "import json,sys; print(next(w['id'] for w in json.load(sys.stdin) if w['slug'] == 'distribuidora-sur'))")
   CONV=$(curl -s -X POST $API/$WS/conversations -H 'X-User-Role: vendedor' | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")
   curl -N -X POST $API/$WS/conversations/$CONV/messages \
     -H 'X-User-Role: vendedor' -H 'Content-Type: application/json' \
     -d '{"content": "¿Cuál es la hora de corte en Z5?"}'
   ```

9. Levantá la interfaz web en otra terminal (con `make dev-api` corriendo) y abrí `http://localhost:5173`:
   ```bash
   make dev-web
   ```
   Ya funcionan los workspaces, roles, conversaciones y la base de conocimiento; el chat en la web llega en la Fase 9.

> **Identidad simulada:** el header `X-User-Role` reemplaza al login en esta demo y cualquiera puede enviarlo. `get_request_context` (`api/deps.py`) es el único punto a cambiar por autenticación real.

## Métricas

Baseline del 2026-12-26 con `gemini-3.5-flash-lite` (prompt `v1`): 40 casos, 20 por workspace, evaluados de punta a punta con el mismo agente que usa la API. Las métricas son deterministas (anclas, regex y *canary tokens*), sin LLM como juez.

| Métrica | Resultado | Objetivo |
|---|---|---|
| RBAC & Tenant Isolation Compliance | **100 %** | 100 % (bloqueante) |
| Citation Grounding, estructural (la cita se recuperó en el turno) | **100 %** | 100 % |
| Citation Grounding, semántica (la cita contiene la evidencia esperada) | **96,4 %** | ≥ 90 % |
| Retrieval Hit Rate@K | **100 %** | ≥ 90 % |
| Abstention Accuracy | **97,5 %** | ≥ 90 % |
| Answer Fact Coverage | **100 %** | ≥ 85 % |
| Latencia p50 / p95 | 6,7 s / 18,2 s | — |

Es una sola corrida sobre documentos ficticios escritos para este proyecto: sirve para detectar regresiones, no para predecir el rendimiento con documentos reales. El único fallo de abstención y las citas observadas están analizados en el [reporte completo](evals/baselines/2026-12-26-gemini-3.5-flash-lite/report.md).

**Ablación de retrieval** (`make eval-retrieval`, 27 casos con respuesta, una búsqueda por caso):

| Canal | Hit Rate@6 | Recall@6 |
|---|---|---|
| Vectorial | 0,96 | 0,92 |
| Léxico (FTS) | 0,93 | 0,88 |
| Códigos | 0,44 | 0,38 |
| **Híbrido (RRF)** | **1,00** | **0,97** |

**Cómo reproducirlas** (requiere `make seed` y consume unas 140 llamadas a Gemini):

```bash
LLM_RPM=12 make eval                              # suite completa
LLM_RPM=12 make eval ARGS="--resume <run_id>"     # continuar si se agotó la cuota
LLM_RPM=12 make eval-smoke                        # 8 casos
```

`LLM_RPM=12` corresponde a una cuota de 15 RPM; con un valor bajo, como 4, las abstenciones largas se acercan al timeout de 90 s. El comando termina con error si hay una violación de permisos (código 1) o si faltan casos (código 2); para `make` ambos son un fallo.

## Comandos principales (`Makefile`)

| Comando | Descripción |
|---|---|
| `make setup` | Instala las dependencias del backend (`uv sync`) y del frontend (`npm ci`) |
| `make db-up` / `make db-down` | Inicia o detiene el contenedor de PostgreSQL (`127.0.0.1:5434`) |
| `make db-reset` | Elimina el volumen de datos y recrea PostgreSQL desde cero |
| `make migrate` | Ejecuta las migraciones SQL pendientes con verificación de checksum |
| `make seed-assets` | Regenera los PDF, DOCX, MD y TXT de `seeds/*/files/` desde sus fuentes |
| `make seed` | Recrea los workspaces demo a través del pipeline real de ingesta |
| `make eval-retrieval` | Compara vectorial, léxico, códigos e híbrido (Hit Rate y Recall) |
| `make eval` | Corre los 40 casos end-to-end contra Gemini y genera el reporte en `evals/reports/` (consume cuota) |
| `make eval-smoke` | Lo mismo con 8 casos: cruce, código, abstención y RBAC de cada workspace |
| `make dev-api` | Levanta el backend FastAPI en `http://localhost:8000` |
| `make dev-web` | Levanta el frontend con Vite en `http://localhost:5173` (proxy `/api` al backend) |
| `make check` | Backend: `ruff`, `mypy --strict` y tests unitarios. Frontend: ESLint, Prettier, `tsc` y Vitest |
| `make test-int` | Ejecuta los tests de integración (migraciones, RLS, aislamiento y triggers) |
| `make test-llm` | Smoke test en vivo contra Gemini (requiere `GEMINI_API_KEY` y consume cuota) |
