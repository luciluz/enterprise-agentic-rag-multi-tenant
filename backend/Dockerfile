# syntax=docker/dockerfile:1
# Contexto de build: la raíz del repo (necesita backend/ y seeds/).

FROM ghcr.io/astral-sh/uv:0.14.0-python3.12-trixie-slim AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app/backend

# Las dependencias van en su propia capa: cambiar el código no las reinstala.
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

COPY backend/src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev


FROM python:3.12-slim-trixie AS runtime
ENV PATH=/app/backend/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN useradd --uid 1000 --create-home app \
    && install -d -o app -g app /app/data/uploads

# Se conserva la estructura del repo: `settings.py` ubica migraciones y seeds por ruta relativa.
WORKDIR /app/backend
COPY --from=build /app/backend /app/backend
COPY backend/migrations ./migrations
COPY seeds /app/seeds

USER app
EXPOSE 8000

# Un solo proceso: el worker de ingesta y el rate limiter de Gemini viven dentro del API.
CMD ["sh", "-c", "copiloto migrate && exec uvicorn copiloto.api.app:create_app --factory --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 5"]
