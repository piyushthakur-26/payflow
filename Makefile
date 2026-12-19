# PayFlow developer commands. Run `make help` for the list.
SHELL := /bin/bash
UV := env -u VIRTUAL_ENV uv
PY := $(UV) run python
HAS_DOCKER := $(shell command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1 && echo yes)
PSQL_ADMIN ?= psql -h localhost -d postgres
SEED ?= 7
-include local.mk

.DEFAULT_GOAL := help
.PHONY: help setup db db-local migrate seed datagen dev api mcp policy web test test-unit cov lint fmt typecheck \
        eval-smoke eval-full ablation e2e screenshots audit docker-build clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

setup: ## Install Python + frontend dependencies and git hooks
	$(UV) sync
	@[ -f .env ] || cp .env.example .env
	-$(UV) run pre-commit install
	@if [ -f frontend/package.json ]; then cd frontend && npm install; fi

db: ## Start Postgres (docker compose, or an already-running local server) and migrate
ifeq ($(HAS_DOCKER),yes)
	docker compose up -d db
	@until docker compose exec -T db pg_isready -U payflow >/dev/null 2>&1; do sleep 1; done
else
	@echo "Docker not available -> using the local Postgres server on localhost:5432"
	$(MAKE) db-local
endif
	$(MAKE) migrate

db-local: ## Create the payflow role and database on a local Postgres server (no Docker)
	@$(PSQL_ADMIN) -tc "select 1 from pg_roles where rolname='payflow'" | grep -q 1 || \
		$(PSQL_ADMIN) -c "create role payflow login createdb createrole password 'payflow'"
	@$(PSQL_ADMIN) -tc "select 1 from pg_database where datname='payflow'" | grep -q 1 || \
		$(PSQL_ADMIN) -c "create database payflow owner payflow"

migrate: ## Apply Alembic migrations to DATABASE_URL
	$(UV) run alembic -c backend/db/alembic.ini upgrade head

datagen: ## Generate the mock company, invoices (PDF/PNG) and labels (deterministic, SEED=7)
	$(PY) -m backend.datagen --seed $(SEED)

seed: ## Load the mock ERP (vendors, POs, GRNs, ledger) into Postgres
	$(PY) -m backend.db.seed --reset

api: ## Run the FastAPI backend with reload
	$(UV) run uvicorn backend.app.main:app --reload --port $${PORT:-8000}

mcp: ## Run the ERP MCP server alone on :8002 (needs MCP_AUTH_TOKEN)
	$(PY) -m backend.mcp_erp --port 8002

policy: ## Run the A2A policy & fraud service
	$(UV) run uvicorn policy_agent.server:app --reload --port $${POLICY_PORT:-8001}

web: ## Run the Next.js frontend
	cd frontend && npm run dev

dev: ## Full local stack (docker compose if available, else db + api + policy + web as processes)
ifeq ($(HAS_DOCKER),yes)
	docker compose up --build
else
	$(MAKE) db
	@trap 'kill 0' EXIT; $(MAKE) policy & $(MAKE) api & $(MAKE) web & wait
endif

test: ## Run all tests (integration tests need `make db`)
	$(UV) run pytest

test-unit: ## Unit tests only (no database, no network)
	$(UV) run pytest backend/tests/unit policy_agent/tests

cov: ## Tests with coverage
	$(UV) run pytest --cov --cov-report=term-missing

lint: ## Ruff lint + format check + mypy
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run mypy

fmt: ## Auto-format
	$(UV) run ruff check --fix .
	$(UV) run ruff format .

typecheck: ## mypy (strict) on backend/ and policy_agent/
	$(UV) run mypy

eval-smoke: ## 20-invoice smoke eval on recorded model responses (the CI gate)
	$(PY) -m evals.run --split smoke --pipeline agent --llm replay --gate

eval-full: ## All splits, agent + baseline, real models (needs API keys)
	$(PY) -m evals.run --split all --pipeline agent --llm live
	$(PY) -m evals.run --split all --pipeline baseline --llm live

ablation: ## Baseline -> full system ablation table on the test split
	$(PY) -m evals.run --split test --ablation --llm live

e2e: ## Playwright end-to-end tests (needs `make db seed`; starts the policy service, API and web itself)
	cd frontend && npx playwright test

screenshots: ## Refresh docs/screenshots from a running e2e stack
	cd frontend && SCREENSHOTS=1 npx playwright test screenshots

audit: ## Secret scan over the full git history (+ LOCAL_AUDIT from an untracked local.mk, if any)
	gitleaks git --no-banner --redact .
	@if [ -n "$(LOCAL_AUDIT)" ]; then $(LOCAL_AUDIT); fi

docker-build: ## Build the API, policy and web images
	docker build -f infra/docker/api.Dockerfile -t payflow-api .
	docker build -f infra/docker/policy.Dockerfile -t payflow-policy .
	docker build -f infra/docker/web.Dockerfile -t payflow-web frontend

clean: ## Remove caches
	rm -rf .pytest_cache .mypy_cache .ruff_cache .hypothesis htmlcov .coverage
