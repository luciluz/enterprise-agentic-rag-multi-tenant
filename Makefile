export PATH := $(HOME)/.local/bin:$(PATH)

.PHONY: setup db-up db-down db-reset migrate dev-api lint format typecheck test test-int test-llm check \
	seed-assets seed eval-retrieval

setup:
	cd backend && uv sync

db-up:
	docker compose up -d --wait db

db-down:
	docker compose stop db

db-reset:
	docker compose down -v
	docker compose up -d --wait db

migrate:
	cd backend && uv run copiloto migrate

dev-api:
	cd backend && uv run uvicorn copiloto.api.app:create_app --factory --reload --port 8000

lint:
	cd backend && uv run ruff check src tests
	cd backend && uv run ruff format --check src tests

format:
	cd backend && uv run ruff format src tests
	cd backend && uv run ruff check --fix src tests

typecheck:
	cd backend && uv run mypy src

test:
	cd backend && uv run pytest

test-int:
	cd backend && uv run pytest -m integration

test-llm:
	cd backend && uv run pytest -m llm

check: lint typecheck test

seed-assets:
	cd backend && uv run python ../seeds/build_assets.py

seed:
	cd backend && uv run copiloto seed --reset

eval-retrieval:
	cd backend && uv run copiloto eval-retrieval
