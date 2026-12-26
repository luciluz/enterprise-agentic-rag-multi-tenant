export PATH := $(HOME)/.local/bin:$(PATH)

.PHONY: setup db-up db-down db-reset migrate dev-api dev-web lint format typecheck test test-int test-llm check check-web \
	seed-assets seed eval-retrieval eval eval-smoke \
	up down logs demo

COMPOSE_FULL := docker compose --profile full
# El contenedor del API escribe en ./data/uploads con el usuario del host.
export APP_UID := $(shell id -u)
export APP_GID := $(shell id -g)

setup:
	cd backend && uv sync
	cd frontend && npm ci

db-up:
	docker compose up -d --wait db

db-down:
	docker compose stop db

db-reset:
	$(COMPOSE_FULL) down -v
	docker compose up -d --wait db

migrate:
	cd backend && uv run copiloto migrate

dev-api:
	cd backend && uv run uvicorn copiloto.api.app:create_app --factory --reload --port 8000

dev-web:
	cd frontend && npm run dev

lint:
	cd backend && uv run ruff check src tests
	cd backend && uv run ruff format --check src tests

format:
	cd backend && uv run ruff format src tests
	cd backend && uv run ruff check --fix src tests
	cd frontend && npm run format

typecheck:
	cd backend && uv run mypy src

test:
	cd backend && uv run pytest

test-int:
	cd backend && uv run pytest -m integration

test-llm:
	cd backend && uv run pytest -m llm

check: lint typecheck test check-web

check-web:
	cd frontend && npm run lint && npm run typecheck && npm run test

seed-assets:
	cd backend && uv run python ../seeds/build_assets.py

seed:
	cd backend && uv run copiloto seed --reset

eval-retrieval:
	cd backend && uv run copiloto eval-retrieval

# 8 casos: cruce, código, abstención y RBAC en cada workspace.
SMOKE_CASES := dist-cross-001,dist-code-001,dist-abst-001,dist-rbac-003,clin-cross-001,clin-code-001,clin-abst-001,clin-rbac-001

# ARGS agrega opciones, por ejemplo: make eval ARGS="--resume <run_id>"
eval:
	cd backend && uv run copiloto eval --sleep 6 $(ARGS)

eval-smoke:
	cd backend && uv run copiloto eval --sleep 6 --ids $(SMOKE_CASES) $(ARGS)

# ── Stack dockerizado completo (db + api + web) ──
up:
	@mkdir -p data/uploads
	$(COMPOSE_FULL) up -d --build --wait

# Conserva los datos; para borrarlos: make db-reset
down:
	$(COMPOSE_FULL) down

logs:
	$(COMPOSE_FULL) logs -f --tail=100

demo:
	@grep -qE '^GEMINI_API_KEY=[^[:space:]#]' .env 2>/dev/null || \
		{ echo "Falta GEMINI_API_KEY en .env (cp .env.example .env y completala)."; exit 1; }
	@$(MAKE) --no-print-directory up
	$(COMPOSE_FULL) exec -T api copiloto seed --reset
	@echo ""
	@echo "Copiloto Interno está listo: http://localhost:5173"
