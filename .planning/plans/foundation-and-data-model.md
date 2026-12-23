# Plan: foundation-and-data-model

**Spec**: .planning/specs/foundation-and-data-model.md
**Epic**: disaster-damage-triage (Feature 1)
**Created**: 2026-12-22
**Status**: draft
**Mode**: full-stack (mostly backend; the frontend is a skeleton only)

The spec and `.planning/specs/_shared-contracts.md` are binding. The contracts' R3 (`received_at`), R4 (the `report_effective_locations` view) and R8 (columns moved into Feature 1) are already in the spec.

---

## Architecture decisions made while planning

| Decision | Alternative | Why |
|---|---|---|
| **Sync SQLAlchemy 2 with psycopg 3** | async SQLAlchemy with asyncpg | The worker is a plain loop and the Queue protocol in the spec takes a sync session. FastAPI runs sync endpoints in a thread pool, which is fine at this scale. Avoids mixing async and sync code in the LangGraph nodes later. |
| **Four small Alembic migrations, not one** | a single initial migration | Each one goes into its own reviewable commit with its own constraint tests. All four belong to Feature 1, so the spec's "first migration" becomes "the first four". |
| **Migrations hand-written; ORM models mirror them** | `alembic revision --autogenerate` | Autogenerate can't handle partial indexes on geography columns, HNSW indexes, triggers or views reliably. A drift test (task 25) catches any mismatch between the models and the database. |
| **Layers: router → manager → repository or queue** | routers querying the database | Follows the user's layering rules, adapted to Python: routers stay thin, managers hold the logic, repositories and the queue do the database work. |
| **No per-table repositories yet** | build them all now | The spec only creates the tables. Each later feature adds the repositories it needs, so none are built before something uses them. Tests insert rows directly through the ORM. |
| **Tests truncate tables instead of rolling back a transaction** | wrap each test in a transaction | The concurrency tests need committed rows that other connections can see. |

---

## Components

| Component | Type | Purpose |
|---|---|---|
| `Settings` | Config (pydantic-settings) | Every environment variable, including the queue timings. |
| `SessionFactory` / `get_session` | DB infrastructure | Engine, sessionmaker and the FastAPI dependency. |
| Enums (`SourceType`, `LocationSource`, `DamageType`, `Severity`, `ExtractionStatus`, `IncidentStatus`, `EventKind`, `Actor`, `JobStatus`) | Domain | `StrEnum`s that mirror the database `CHECK` constraints. |
| ORM models (`Report`, `ReportExtraction`, `Incident`, `IncidentEvent`, `IncidentReport`, `MergeBlock`, `QueueJob`) | Data | SQLAlchemy declarative models. |
| Alembic migrations 0001–0004 | Data | Extensions, the trigger function, every table and index, and the view. |
| `Queue` protocol and `Job` | Interface | The queue contract that both Postgres and Kafka implement. |
| `backoff()` | Pure function | Exponential retry delay, capped. |
| `PostgresQueue` | Queue implementation | `enqueue`, `claim`, `complete`, `fail` and `stats` on `queue_jobs`. |
| `SystemRepository` | Repository | Database ping and installed extension versions. |
| `HealthManager` | Manager | Combines the database, extension and queue checks into one health result. |
| `health` router | Router | `GET /api/v1/health`. |
| Error handling | API infrastructure | Exception handlers that produce the contract's `{error: {code, message, status, details}}` shape. |
| Worker entry point | Process | A stub polling loop that claims nothing yet. Feature 3 fills it in. |
| `api` client (TypeScript) | Frontend infrastructure | Fetch wrapper with snake_case ↔ camelCase conversion and `error.message` extraction. |
| `HealthPage` | Frontend component | Placeholder page that shows the health result in loading, error and success states. |

## File locations

| File | Location | Purpose |
|---|---|---|
| `pyproject.toml`, `.python-version`, `uv.lock` | `backend/` | Dependencies and settings for ruff, mypy and pytest. |
| `Dockerfile` | `backend/` | One image used by both the `api` and `worker` services. |
| `alembic.ini` | `backend/` | Alembic configuration. |
| `env.py` | `backend/migrations/` | Reads `DATABASE_URL` from `Settings`. |
| `0001_extensions_and_trigger.py` … `0004_queue_jobs_and_view.py` | `backend/migrations/versions/` | The four migrations. |
| `config.py` | `backend/app/` | `Settings`. |
| `main.py` | `backend/app/` | `create_app()` app factory. |
| `session.py`, `base.py` | `backend/app/db/` | Engine and session; declarative base. |
| `enums.py` | `backend/app/domain/` | Enums. |
| `reports.py`, `incidents.py`, `queue_jobs.py` | `backend/app/models/` | ORM models, grouped by area. |
| `base.py`, `backoff.py`, `postgres.py` | `backend/app/queue/` | Protocol and `Job`; retry delays; Postgres implementation. |
| `system_repository.py` | `backend/app/repositories/` | Ping and extension versions. |
| `health_manager.py` | `backend/app/managers/` | Health result. |
| `health.py` | `backend/app/api/routers/` | Router. |
| `errors.py` | `backend/app/api/` | Error shape and exception handlers. |
| `main.py` | `backend/app/worker/` | Worker loop stub. |
| `conftest.py` and `test_*.py` | `backend/tests/` | Fixtures and tests. |
| `Dockerfile` | `db/` | `postgis/postgis:16` with pgvector added. |
| `docker-compose.yml`, `.env.example`, `Makefile` | repo root | Local stack, settings template, shortcut commands. |
| Vite scaffold | `frontend/` | `package.json`, `vite.config.ts`, `tsconfig*.json`, `eslint.config.js`, `index.html`, `src/main.tsx`. |
| `api.ts`, `caseConvert.ts` | `frontend/src/lib/` | API client and key conversion. |
| `HealthPage.tsx` | `frontend/src/pages/` | Placeholder page. |

## Files to change

| File | What changes | Why |
|---|---|---|
| `README.md` | Adds setup and run instructions | It's a one-line title today. |
| `CLAUDE.md` | Replaces "no code yet" with the real build, test, lint and single-test commands | `CLAUDE.md` says to record the real commands once tooling exists. |
| `.gitignore` (new) | Python, Node, `.env` and Docker volume entries | There isn't one yet. |
| `.planning/epics/disaster-damage-triage.md` | Feature 1 → `planned`, linked to this plan | Epic tracking. |

---

## Tasks

Each task is one commit, touches at most 3 files (except generated scaffolding), and writes its tests first where there's logic to test.

### Phase 1: Tooling and local stack

| # | Task | Files | Test |
|---|---|---|---|
| 1 | Backend project: dependencies (fastapi, uvicorn, sqlalchemy, psycopg[binary], alembic, geoalchemy2, pgvector, pydantic-settings; dev: pytest, ruff, mypy, httpx), plus ruff, mypy and pytest settings | `backend/pyproject.toml`, `backend/.python-version`, `.gitignore` | `uv sync`, then `ruff check` and `mypy` run clean on an empty package |
| 2 | Database image and Compose file (only the `db` service for now, with a healthcheck and a named volume), plus the settings template | `db/Dockerfile`, `docker-compose.yml`, `.env.example` | `docker compose up -d db`; `SELECT * FROM pg_available_extensions` lists `postgis` and `vector` |
| 3 | `Settings`: `DATABASE_URL`, `TEST_DATABASE_URL`, `QUEUE_LEASE_S=60`, `QUEUE_MAX_ATTEMPTS=5`, `QUEUE_BACKOFF_BASE_S=2`, `QUEUE_BACKOFF_MAX_S=60`, `QUEUE_POLL_INTERVAL_S=1`, `WORKER_ID` | `backend/app/config.py`, `backend/tests/test_config.py` | Defaults load; environment variables override them; an invalid value fails with a clear error |
| 4 | Frontend scaffold: Vite React TypeScript template, Vitest and Testing Library, ESLint, `maplibre-gl` installed, `/api` proxied to `localhost:8000` | `frontend/` (generated) | `npm run build` and `npm run lint` pass |

### Phase 2: Database (depends on 1–3)

| # | Task | Files | Test |
|---|---|---|---|
| 5 | Engine, session factory and declarative base | `backend/app/db/session.py`, `backend/app/db/base.py` | Covered by the task 6 fixture |
| 6 | Test fixtures: create the test database if it's missing, run `alembic upgrade head` once per session, truncate every table except `alembic_version` between tests, and provide a `session` fixture | `backend/tests/conftest.py`, `backend/alembic.ini`, `backend/migrations/env.py` | A smoke test connects and runs `SELECT 1` |
| 7 | Enums | `backend/app/domain/enums.py`, `backend/tests/test_enums.py` | Each enum's values exactly match the spec lists (this guards against drift from the `CHECK` constraints) |
| 8 | Migration 0001: `CREATE EXTENSION IF NOT EXISTS` for `uuid-ossp`, `postgis` and `vector`, plus the `update_updated_at()` function | `backend/migrations/versions/0001_extensions_and_trigger.py`, `backend/tests/test_migrations.py` | Extensions are present after upgrade; edge case 10 (running upgrade twice is harmless); edge case 11 (missing pgvector gives a clear error) |
| 9 | Migration 0002 and models: `reports` (including `content_hash`, `photo_taken_at`, `received_at`, `exif` in `location_source`, and the at-least-one-content check) and `report_extractions` (including `source_extraction_id`, `vector(768)` and the HNSW index) | `backend/migrations/versions/0002_reports_and_extractions.py`, `backend/app/models/reports.py`, `backend/tests/test_schema_reports.py` | A report with no text, photo or audio is rejected; a duplicate active `client_submission_id` is rejected but allowed again after soft delete; a bad `location_source` is rejected; an embedding of the wrong size is rejected |
| 10 | Migration 0003 and models: `incidents` (including `version` and `closed_reason`, the `merged_into_id` check and the trigger), `incident_events` (all 8 kinds), `incident_reports` (unique active link per report) and `merge_blocks` (ordered-pair check, unique active pair) | `backend/migrations/versions/0003_incidents.py`, `backend/app/models/incidents.py`, `backend/tests/test_schema_incidents.py` | Edge case 6 (a second active link is rejected; allowed after soft delete); edge case 7 (an out-of-order pair is rejected); the `updated_at` trigger fires; `merged_into_id` without `status = merged` is rejected |
| 11 | Migration 0004 and model: `queue_jobs` (unique `(topic, dedupe_key)`, the partial index for claimable jobs) and the `report_effective_locations` view | `backend/migrations/versions/0004_queue_jobs_and_view.py`, `backend/app/models/queue_jobs.py`, `backend/tests/test_schema_queue_and_view.py` | A duplicate `(topic, dedupe_key)` is rejected; the view returns location, accuracy and source for active reports only |
| 12 | Full migration round trip | `backend/tests/test_migrations.py` | In a separate database: upgrade to head, downgrade to base (nothing left), upgrade again |

### Phase 3: Queue (depends on 11)

| # | Task | Files | Test |
|---|---|---|---|
| 13 | `Queue` protocol, `Job` dataclass, `JobStatus` usage | `backend/app/queue/base.py` | Type-checked by mypy; behaviour tested through `PostgresQueue` |
| 14 | `backoff(attempt)`: base × 2^(attempt−1), capped at the maximum, with settings injected | `backend/app/queue/backoff.py`, `backend/tests/test_backoff.py` | 2, 4, 8, 16, 32, then 60 s; never above the cap |
| 15 | `PostgresQueue.enqueue`: runs in the caller's session, and a duplicate `dedupe_key` does nothing (`ON CONFLICT DO NOTHING`, returning the existing ID) | `backend/app/queue/postgres.py`, `backend/tests/test_queue_enqueue.py` | Edge case 4 (duplicate dedupe key); requirement 5 (report and job commit together, and a rollback leaves neither) |
| 16 | `claim`: one `UPDATE … WHERE id IN (SELECT … FOR UPDATE SKIP LOCKED LIMIT n) RETURNING *`. Claimable means `pending` and `run_at <= now()`, or `processing` with `locked_until < now()`. Sets the lease, `locked_by` and `attempts + 1`. Uses only the database's `now()`. | `backend/app/queue/postgres.py`, `backend/tests/test_queue_claim.py` | Happy path; jobs with a future `run_at` aren't claimed; edge case 2 (an expired lease is reclaimed, tested by setting `locked_until` into the past) |
| 17 | Concurrency test: 50 jobs, 4 threads each with its own session claiming in a loop | `backend/tests/test_queue_concurrency.py` | Edge case 1: every job is claimed exactly once (the sets of claimed jobs cover everything and never overlap) |
| 18 | `complete` and `fail`, both only taking effect when `locked_by` matches. `fail` retries with backoff or marks the job `failed` after `max_attempts`, keeping `last_error`. | `backend/app/queue/postgres.py`, `backend/tests/test_queue_complete_fail.py` | Edge case 3 (a late `complete` after a reclaim does nothing); edge case 5 (repeated failures end in `failed` and the job isn't deleted); `run_at` moves forward by the backoff |
| 19 | `stats()`: counts by status, with every status present even when zero | `backend/app/queue/postgres.py`, `backend/tests/test_queue_stats.py` | Counts are correct after a mix of jobs |

### Phase 4: API and processes (depends on 13–19)

| # | Task | Files | Test |
|---|---|---|---|
| 20 | Error shape, exception handlers, `create_app()` | `backend/app/api/errors.py`, `backend/app/main.py`, `backend/tests/test_errors.py` | An unknown route and a validation error both return the contract's error shape |
| 21 | `SystemRepository` (ping, extension versions) and `HealthManager` | `backend/app/repositories/system_repository.py`, `backend/app/managers/health_manager.py`, `backend/tests/test_health_manager.py` | Everything healthy → `ok`; a missing extension → `degraded` naming it |
| 22 | Health router | `backend/app/api/routers/health.py`, `backend/tests/test_health_api.py` | 200 with extension versions and queue counts; 503 when the database can't be reached (dependency overridden with a broken engine) |
| 23 | Worker stub: polls `claim("extract_report")` every `QUEUE_POLL_INTERVAL_S`, logs, and stops cleanly on SIGTERM | `backend/app/worker/main.py`, `backend/tests/test_worker_stub.py` | One loop iteration with no jobs runs without error; the stop flag ends the loop |
| 24 | Backend image, plus the `api` (migrations run at startup, then uvicorn) and `worker` services in Compose | `backend/Dockerfile`, `docker-compose.yml` | `docker compose up` starts all three; `curl /api/v1/health` returns 200 |
| 25 | Drift test: Alembic `compare_metadata` against the migrated database finds no differences (expected exceptions listed in the test) | `backend/tests/test_model_drift.py` | No differences between the ORM models and the migrated schema |

### Phase 5: Frontend skeleton (depends on 4; runs in parallel with Phases 2–4, joining at 22)

| # | Task | Files | Test |
|---|---|---|---|
| 26 | Key conversion and the API client (`getJson`, `postJson`; pulls out `error.message` and falls back to a default message) | `frontend/src/lib/caseConvert.ts`, `frontend/src/lib/api.ts`, `frontend/src/lib/api.test.ts` | Nested keys convert in both directions; the backend's error message is shown, or a fallback when it's missing |
| 27 | `HealthPage` with loading, error and success states, mounted in `App` | `frontend/src/pages/HealthPage.tsx`, `frontend/src/pages/HealthPage.test.tsx`, `frontend/src/App.tsx` | Renders each state with a mocked fetch; no crash when fields are missing |

### Phase 6: Developer experience and docs (depends on 24, 27)

| # | Task | Files | Test |
|---|---|---|---|
| 28 | Makefile: `up`, `down`, `reset`, `migrate`, `test`, `lint`, `fmt`, `seed` (nice to have) | `Makefile` | Each target runs |
| 29 | Seed script (nice to have): 5 reports, 3 incidents with links and events | `backend/app/scripts/seed.py`, `backend/tests/test_seed.py` | Seeding an empty database works and running it again creates no duplicates |
| 30 | Docs: setup in the README; real commands in CLAUDE.md, including a single test (`uv run pytest tests/test_queue_claim.py::test_name`) | `README.md`, `CLAUDE.md` | A fresh clone following the README reaches a 200 from `/health` |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1, 2, 4 | Separate files and tools |
| B | 7, 13, 14 | Pure code with no database dependency |
| C | Phase 5 (26, 27) alongside Phases 2–4 | The frontend only needs the health endpoint's response shape, which is fixed in the spec |
| D | 20, 23 | Independent of each other once the queue exists |

| Sequential | Depends on | Why |
|---|---|---|
| 5 → 6 | 1–3 | Fixtures need the session and settings |
| 8 → 9 → 10 → 11 → 12 | 6 | The migration chain |
| 15 → 16 → 17 → 18 → 19 | 11, 13, 14 | Same file (`postgres.py`); each method builds on the last |
| 21 → 22 | 19, 20 | Health uses `stats()` and the error shape |
| 24 | 22, 23 | Images need working entry points |
| 25 | 11 | Needs every model and migration |
| 28–30 | 24, 27 | Documents what exists |

---

## Testing plan, mapped to the spec

| Spec item | Test (task) |
|---|---|
| Upgrade creates everything; downgrade removes everything | 12 |
| Report and job in one transaction (requirement 5) | 15 |
| `enqueue` → `claim` → `complete` | 16, 18 |
| `/health` returns 200 with versions and counts | 22 |
| `updated_at` trigger | 10 |
| Frontend renders the health result | 27 |
| Edge case 1: concurrent claims | 17 |
| Edge case 2: crash, then the lease expires and the job is reclaimed | 16 |
| Edge case 3: late `complete` after a reclaim | 18 |
| Edge case 4: duplicate dedupe key | 15, 11 |
| Edge case 5: repeated failures end in `failed` | 18 |
| Edge case 6: second active incident link | 10 |
| Edge case 7: out-of-order merge block | 10 |
| Edge case 8: `embedding_model` recorded | 9 (column present and required when there's an embedding) |
| Edge case 9: wrong phone clock (`received_at`) | 9 (column present; its use is tested in Features 2 and 5) |
| Edge case 10: migrations run twice | 8, 12 |
| Edge case 11: pgvector missing | 8, 21 |
| Empty report rejected | 9 |
| `/health` returns 503 when the database is down | 22 |
| No drift between models and schema | 25 |

**Layers covered:** data (tasks 9–12, 25), business logic (14–19, 21), API (20, 22), UI (26, 27), processes (23, 24).

---

## Risks

- **pgvector on the PostGIS image.** If building from source in `db/Dockerfile` is slow or breaks, try the `postgresql-16-pgvector` apt package first.
- **HNSW index on an empty table.** It builds instantly; recall tuning (`ef_search`) belongs to Feature 5.
- **Apple Silicon.** `postgis/postgis` has had incomplete arm64 support. If the image fails, pin a known multi-arch tag or build `FROM postgres:16` and install PostGIS and pgvector from apt.

---

## Gate 2

**Architecture**
- [x] Follows the project's patterns (layering from the user's rules, adapted to Python; no existing code to conflict with)
- [x] Each layer calls only the layer below (router → manager → repository or queue)
- [x] Components in the right directories (file locations table)

**Task breakdown**
- [x] All files to change are listed
- [x] All new files are listed with their locations
- [x] Each task is small (at most 3 files; the generated Vite scaffold is the one stated exception)
- [x] Dependencies are clear
- [x] Parallel and sequential work are marked

**Testing**
- [x] Data layer tests (9–12, 25)
- [x] Business logic tests (14–19, 21)
- [x] API and integration tests (20, 22, 24)
- [x] UI tests (26, 27)
- [x] Every edge case from the spec is mapped to a test
