# Shortcuts for the local stack. Run `make help` for the list.
BACKEND := backend
FRONTEND := frontend
COMPOSE := docker compose

.DEFAULT_GOAL := help
.PHONY: help up down reset migrate test test-backend test-frontend lint fmt seed recompute

help: ## List the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

up: ## Build and start db, api and the extraction worker
	$(COMPOSE) up -d --build

down: ## Stop the stack (keeps the database and media volumes)
	$(COMPOSE) down

reset: ## Stop the stack and DELETE the database and media volumes (asks first; CONFIRM=1 skips the prompt)
	@if [ "$(CONFIRM)" != "1" ]; then \
		printf "This deletes every row in the local database and every stored photo. Type 'yes' to continue: "; \
		read answer; [ "$$answer" = "yes" ] || { echo "Aborted."; exit 1; }; \
	fi
	$(COMPOSE) down -v

migrate: ## Apply migrations to DATABASE_URL (the compose db by default)
	cd $(BACKEND) && uv run alembic upgrade head

test: test-backend test-frontend ## Run backend and frontend tests

test-backend: ## Backend tests (needs the db service running)
	cd $(BACKEND) && uv run pytest

test-frontend: ## Frontend tests
	cd $(FRONTEND) && npm test

lint: ## ruff, format check, mypy, eslint and the frontend type-checked build
	cd $(BACKEND) && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
	cd $(FRONTEND) && npm run lint && npm run build

fmt: ## Format and auto-fix backend code
	cd $(BACKEND) && uv run ruff check --fix . && uv run ruff format .

seed: ## Insert sample reports and incidents (safe to run twice)
	cd $(BACKEND) && uv run python -m app.scripts.seed

recompute: ## Rescore every open incident after a rules.yaml change (restart api and worker too)
	cd $(BACKEND) && uv run python -m app.priority.recompute
