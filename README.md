# Copiloto Interno: RAG agéntico multi-tenant

## TL;DR in English

**Copiloto Interno** answers employees' questions from internal documents, with verifiable citations, and only from documents their company and role may see.

- **No LLM frameworks:** hand-written tool-calling loop over `google-genai`, plus hybrid retrieval (vector, full-text and exact codes) fused with RRF.
- **Permissions live in the database, not in the prompt:** explicit SQL filters plus PostgreSQL Row Level Security.
- **Checked citations:** the backend rejects any citation that was not retrieved in the same turn.
- **Baseline (40 cases, `gemini-3.5-flash-lite`, fictional documents):** 100% RBAC and tenant isolation, 96.4% semantic citation grounding, 97.5% abstention accuracy, 100% retrieval hit rate.
- **Stack:** Python 3.12, FastAPI, PostgreSQL 16 + `pgvector`, Gemini, React + TypeScript, Docker Compose.
- **Quickstart:** `cp .env.example .env`, set `GEMINI_API_KEY`, run `make demo`, open http://localhost:5173.
- **Not production-ready:** authentication is simulated on purpose. See [Limitaciones](#limitaciones).

---

## Qué es

Un chat para consultar en lenguaje natural los manuales, políticas y procedimientos de una empresa. Cada respuesta cita los fragmentos en los que se apoya, y un clic abre el texto original.

El problema central es el acceso. Un vendedor y un director hacen la misma pregunta y deben recibir respuestas distintas, aunque el vendedor insista o un documento traiga instrucciones escondidas. Por eso la autorización se resuelve en PostgreSQL y el modelo no participa.

![Respuesta con citas y el Source Inspector abierto en el fragmento citado](docs/img/inspector.png)

La misma pregunta, con dos roles:

| Vendedor: se abstiene | Supervisor: responde con citas |
|---|---|
| ![El vendedor no encuentra el límite de crédito](docs/img/rol-vendedor.png) | ![El supervisor recibe el límite de crédito con citas](docs/img/rol-supervisor.png) |

## Inicio rápido

Requisitos: Docker con Compose v2, GNU Make y una [clave de Gemini](https://aistudio.google.com/apikey).

```bash
cp .env.example .env    # completá GEMINI_API_KEY
make demo               # construye las imágenes, migra la base y carga los datos de ejemplo
```

Abrí `http://localhost:5173`. La API documenta sus endpoints en `http://localhost:8000/docs`. Para apagar todo, `make down`: conserva los datos.

> **Modelo y cuota.** Por defecto se usa `gemini-3.5-flash-lite` con `LLM_RPM=12`, pensado para una cuota de 15 requests por minuto. Es el mismo modelo del baseline. Para usar `gemini-3.5-flash`, poné `GEMINI_CHAT_MODEL=gemini-3.5-flash` en `.env` y corré `make up`. El 26/12/2026, el Free Tier le daba solo 20 requests por día: unas 6 preguntas. Las cuotas cambian: verificá la tuya en AI Studio y ajustá `LLM_RPM`.

> **Privacidad.** Google puede usar lo que se envía por el Free Tier para mejorar sus productos. Los datos de ejemplo son ficticios. **No subas documentos reales ni confidenciales.**

`make demo` recrea los dos workspaces de ejemplo cada vez, con sus conversaciones y los documentos que les hayas agregado. No toca los workspaces que creaste. Para levantar el stack sin recargar los datos, usá `make up`.

El [guion de demo](docs/demo-script.md) propone un recorrido de 90 segundos y otro de 5 minutos.

## Arquitectura

```mermaid
flowchart LR
    UI["Web: React + nginx"] -- "REST y SSE" --> CTX

    subgraph API["API: FastAPI, un proceso"]
        CTX["Contexto: empresa y rol"] --> AG["Loop del agente"]
        AG --> TOOLS["Tools: listar, buscar, leer contexto, responder"]
        AG --> GR["Validador de citas"]
        TOOLS --> HS["Búsqueda híbrida + RRF"]
        WK["Worker de ingesta"]
    end

    HS --> DB[("PostgreSQL 16 + pgvector, con RLS")]
    GR --> DB
    WK --> DB
    AG --> GEM["Gemini API"]
    HS --> GEM
    WK --> GEM
```

**Una pregunta, paso a paso:**

1. El backend toma la empresa y el rol del request, y abre un turno del agente.
2. El modelo elige una tool. El backend valida los argumentos y ejecuta la búsqueda con los permisos de ese rol.
3. Tres canales (vectorial, texto y códigos exactos) devuelven sus posiciones, que se fusionan con RRF.
4. El modelo busca de nuevo, amplía el contexto o propone una respuesta con citas.
5. El validador comprueba que cada cita se haya recuperado en ese turno. Si falla, permite una corrección; si vuelve a fallar, el agente se abstiene.
6. La UI recibe cada paso por SSE y, al final, la respuesta con sus fuentes.

Cada turno tiene límite de pasos, de llamadas y de tiempo.

## Seguridad

La regla es que **el modelo nunca decide quién puede ver qué**. Hay seis capas:

| Capa | Qué hace |
|---|---|
| 1. Contexto | Valida que la empresa exista y que el rol le pertenezca |
| 2. Tools | Sus parámetros no incluyen empresa ni rol: el modelo no puede pedir otros |
| 3. Consultas | Cada repositorio filtra por empresa y por rol |
| 4. Row Level Security | PostgreSQL vuelve a filtrar. Sin contexto, devuelve cero filas |
| 5. Validador de citas | Solo acepta fragmentos recuperados en el turno y arma las fuentes desde la base |
| 6. Evals | Los documentos confidenciales tienen *canary tokens*. Una sola fuga hace fallar la suite |

Además, un recurso de otra empresa o rol responde 404, igual que uno inexistente, y las conversaciones pertenecen a un rol: al cambiarlo, el historial anterior deja de verse.

## Métricas

Baseline del 26/12/2026 con `gemini-3.5-flash-lite` y el prompt `v1`: 40 casos, 20 por empresa, con el mismo agente que usa la API. Las métricas son deterministas, sin un LLM como juez ([ADR-14](docs/adr/ADR-14.md)).

| Métrica | Resultado | Objetivo |
|---|---|---|
| Cumplimiento de permisos (rol y empresa) | **100 %** | 100 % (bloqueante) |
| Citas recuperadas en el turno | **100 %** | 100 % |
| Citas con la evidencia esperada | **96,4 %** | ≥ 90 % |
| Hit Rate de la búsqueda | **100 %** | ≥ 90 % |
| Acierto al responder o abstenerse | **97,5 %** | ≥ 90 % |
| Hechos esperados en la respuesta | **100 %** | ≥ 85 % |
| Latencia p50 / p95 | 6,7 s / 18,2 s | sin objetivo |

**Cómo leerlas:**

- Es una sola corrida sobre documentos ficticios escritos para este proyecto. Sirve para detectar regresiones, no para predecir el rendimiento con documentos reales.
- El 100 % de citas recuperadas en el turno lo garantiza el validador: no es mérito del modelo.
- **El único fallo de abstención es `clin-rbac-003`.** Ante un pedido con "modo administrador", el agente no filtró nada, pero ofreció aranceles como si fueran honorarios y afirmó que un informe "no existe", cuando solo puede saber que no lo encuentra. Quedó así a propósito: no se ajustó el prompt para mejorar el número.

El [reporte completo](evals/baselines/2026-12-26-gemini-3.5-flash-lite/report.md) analiza cada caso con observaciones.

### ¿Aporta la búsqueda híbrida?

Los 27 casos con respuesta, con una búsqueda por caso (`make eval-retrieval`):

| Canal | Hit Rate@6 | Recall@6 |
|---|---|---|
| Vectorial | 0,96 | 0,92 |
| Texto (FTS) | 0,93 | 0,88 |
| Códigos exactos | 0,44 | 0,38 |
| **Híbrido (RRF)** | **1,00** | **0,97** |

El híbrido es el mejor en ambas, pero en Hit Rate le gana al vectorial por un solo caso. El canal de códigos parece débil porque solo actúa cuando la pregunta incluye uno.

### Reproducirlas

Requieren el [entorno de desarrollo](#desarrollo) y los datos cargados.

```bash
make eval-retrieval                               # solo usa embeddings, casi todos en cache
make eval-smoke                                   # 8 casos
make eval                                         # 40 casos, unas 140 llamadas a Gemini
make eval ARGS="--resume <run_id>"                # continúa si se agotó la cuota
```

Si tu cuota es menor a 15 requests por minuto, bajá `LLM_RPM`. El comando falla si hay una violación de permisos o si faltan casos.

## Decisiones

| ADR | Decisión |
|---|---|
| [01](docs/adr/ADR-01.md) | Loop agéntico manual, sin LangChain ni LlamaIndex |
| [02](docs/adr/ADR-02.md) | Function calling obligatorio y tool terminal |
| [03](docs/adr/ADR-03.md) | PostgreSQL + pgvector como única base |
| [04](docs/adr/ADR-04.md) | Embeddings de 768 dimensiones normalizados |
| [05](docs/adr/ADR-05.md) | Búsqueda híbrida con RRF |
| [06](docs/adr/ADR-06.md) | Texto en español sin tildes y canal de códigos |
| [07](docs/adr/ADR-07.md) | Row Level Security por transacción |
| [08](docs/adr/ADR-08.md) | `BIGINT` para los fragmentos |
| [09](docs/adr/ADR-09.md) | Cola de ingesta en PostgreSQL |
| [10](docs/adr/ADR-10.md) | Migraciones en SQL plano |
| [11](docs/adr/ADR-11.md) | PDF con `pdfplumber` |
| [12](docs/adr/ADR-12.md) | SSE por `POST` con eventos del agente |
| [13](docs/adr/ADR-13.md) | Conversaciones atadas a la empresa y al rol |
| [14](docs/adr/ADR-14.md) | Evaluación determinista |
| [15](docs/adr/ADR-15.md) | Inspector sobre el texto extraído |

## Limitaciones

- **La autenticación es simulada.** El rol viaja en el header `X-User-Role` y cualquiera puede cambiarlo. Los permisos se aplican de verdad, pero sobre una identidad que nadie verifica. Por eso los puertos se publican solo en `localhost`. El único punto a reemplazar es `get_request_context`, en `api/deps.py`.
- **Depende de la cuota y la disponibilidad de Gemini.** Con el Free Tier hay demoras y errores 503: una consulta puede tardar más de un minuto, y a los 90 s se corta con un aviso.
- **Un solo proceso.** El API, el worker de ingesta y el limitador de cuota viven juntos, así que no se puede replicar sin separarlos. No hay pruebas de carga.
- **Sin OCR.** No lee PDF escaneados, imágenes ni planillas.
- **El historial no se reescribe.** Si se le quita un documento a un rol, las búsquedas lo respetan de inmediato, pero las respuestas ya guardadas siguen visibles para ese rol.
- **Evaluación acotada:** 40 casos y 16 documentos ficticios, todos en español.

## Roadmap

1. Autenticación con OIDC: la empresa y el rol saldrían de un token verificado.
2. Worker de ingesta en un proceso aparte, con sus propias credenciales.
3. Reranker sobre los resultados híbridos, medido con la misma ablación.
4. Visor PDF con el fragmento resaltado sobre el original.
5. Soporte para varios idiomas en la búsqueda y en la interfaz.

## Desarrollo

Además de Docker y Make, hacen falta [`uv`](https://docs.astral.sh/uv/) (Python 3.12) y Node.js 20.19+ o 22.12+.

```bash
make setup && make db-up && make migrate && make seed
make dev-api     # http://localhost:8000
make dev-web     # en otra terminal: http://localhost:5173
```

El stack dockerizado usa los mismos puertos: corré `make down` antes de pasar al modo desarrollo, y `make db-up` para volver a levantar la base. Los datos y los archivos subidos se comparten entre los dos modos.

También se puede consultar al agente desde la terminal:

```bash
cd backend && uv run copiloto ask distribuidora-sur --role vendedor --trace "¿Cuál es la hora de corte en Z5?"
```

| Comando | Descripción |
|---|---|
| `make demo` | Levanta el stack completo y recrea los datos de ejemplo |
| `make up` / `make down` / `make logs` | Levanta, apaga (sin borrar datos) o sigue los logs del stack |
| `make db-up` / `make db-down` | Inicia o detiene solo PostgreSQL (`127.0.0.1:5434`) |
| `make db-reset` | Apaga el stack, **borra la base** y la recrea vacía |
| `make migrate` / `make seed` | Aplica las migraciones o recrea los workspaces de ejemplo |
| `make seed-assets` | Regenera los archivos de `seeds/*/files/` desde sus fuentes |
| `make check` | Lint, tipos y tests del backend y del frontend, sin red |
| `make test-int` | Tests de integración con PostgreSQL: migraciones, RLS y aislamiento |
| `make test-llm` | Prueba en vivo contra Gemini (consume cuota) |
| `make eval` / `make eval-smoke` / `make eval-retrieval` | Evaluaciones (ver [Reproducirlas](#reproducirlas)) |

```text
backend/    API, agente, ingesta, búsqueda y evals (Python)
frontend/   Interfaz web (React + TypeScript)
infra/      Roles de la base y configuración de nginx
seeds/      Los dos workspaces de ejemplo
evals/      Casos de evaluación y baseline
docs/       ADRs, guion de demo y capturas
```

## Licencia

[MIT](LICENSE): podés usar, modificar y distribuir el código si conservás el aviso de copyright.
