# Shortcuts for the local stack. Run `make help` for the list.
BACKEND := backend
FRONTEND := frontend
COMPOSE := docker compose

.DEFAULT_GOAL := help
.PHONY: help up down reset migrate test test-backend test-frontend lint fmt seed recompute
.PHONY: evals-template evals-photos evals-import evals-version evals-validate evals-record evals-run evals-tune evals-report storm test-evals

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

test-evals: ## The eval baseline gate and storm tests (left out of make test)
	cd $(BACKEND) && uv run pytest -m "eval or storm"

lint: ## ruff, format check, mypy, eslint and the frontend type-checked build
	cd $(BACKEND) && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
	cd $(FRONTEND) && npm run lint && npm run build

fmt: ## Format and auto-fix backend code
	cd $(BACKEND) && uv run ruff check --fix . && uv run ruff format .

seed: ## Insert sample reports and incidents (safe to run twice)
	cd $(BACKEND) && uv run python -m app.scripts.seed

recompute: ## Rescore every open incident after a rules.yaml change (restart api and worker too)
	cd $(BACKEND) && uv run python -m app.priority.recompute

EVALS := cd $(BACKEND) && uv run python -m app.evals
STORM := cd $(BACKEND) && uv run python -m app.storm

evals-template: ## Write the empty eval sheet tabs into evals/dataset/sheet (never overwrites rows)
	$(EVALS) import-sheet --write-template

evals-photos: ## Prepare eval photos from PHOTOS=<originals folder> (FORCE=1 replaces changed ones)
	@test -n "$(PHOTOS)" || { echo "Set PHOTOS to your originals folder, e.g. make evals-photos PHOTOS=~/triage-photos"; exit 2; }
	$(EVALS) prepare-photos "$(PHOTOS)" $(if $(FORCE),--force)

evals-import: ## Import evals/dataset/sheet into reports.jsonl and LICENSES.md
	$(EVALS) import-sheet

evals-version: ## Stamp evals/dataset/dataset_version (after any dataset change)
	$(EVALS) version

evals-validate: ## Check the eval dataset (CACHE=1 also needs a recorded extraction per report)
	$(EVALS) validate $(if $(CACHE),--cache)

evals-record: ## Fill the replay cache with live model calls (MAX_CALLS=N stops early)
	$(EVALS) record $(if $(MAX_CALLS),--max-calls $(MAX_CALLS))

evals-run: ## Replay SPLIT=dev|test|all and write evals/results (ORDERS=N adds shuffled orders)
	@test -n "$(SPLIT)" || { echo "Set SPLIT=dev, test or all"; exit 2; }
	$(EVALS) run --split $(SPLIT) $(if $(ORDERS),--orders $(ORDERS))

evals-tune: ## Search the merge thresholds on the dev split (GRID=small for a quick check)
	$(EVALS) tune $(if $(GRID),--grid $(GRID))

evals-report: ## Write the README results table from evals/results (CHECK=1 only compares, exit 1 on a diff)
	$(EVALS) report --readme $(if $(CHECK),--check)

storm: ## Replay the 500-report storm with a worker kill on a fresh triage_storm_eval (REPORTS=N, DURATION=2m)
	$(STORM) run --reports $(or $(REPORTS),500) --duration $(or $(DURATION),10m) \
		--chaos kill-worker --chaos-at 0.4 --chaos-down 10s --resubmit-rate 0.05
