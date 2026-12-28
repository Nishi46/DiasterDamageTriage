# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project status

Features 1, 5 and 6 (foundation, merge engine, ranking) are done. Features 2–4 (report intake, extraction worker, dispatcher live map) are done at their current scope (D13 cut the rest). Feature 9's tools and storm replay are built; its numbers wait on the labelled dataset and the recorded cache. Week 4 (`.planning/plans/week-4.md`, D13 and D14) builds Feature 7 (incident detail), Feature 8 (work orders) and, from Feature 11, CI, the README and the demo script; the hosted demo is deferred, with `.planning/plans/ship.md` kept as written. Features 10 (Kafka), 12 (voice) and 13 (landmark location) are cut, as are the Ollama fallback and LangSmith tracing. The source of truth for requirements is `Disaster damage triage project scope.md`. Read it before planning any feature. The plan is in `.planning/epics/disaster-damage-triage.md` (13 features). Each feature's spec is in `.planning/specs/`. `.planning/specs/_shared-contracts.md` is binding for every feature: its *Cross-spec resolutions* section overrides individual specs where they differ (locking order, `received_at`, the `report_effective_locations` view, the replay cache).

## Commands

Run from the repo root unless a `cd` is shown. The backend tests need the `db` service running (`docker compose up -d db`).

| Task | Command |
| --- | --- |
| Start db, api and the extraction worker | `make up` (`make down` to stop) |
| Delete the database volume | `make reset` (asks first; `CONFIRM=1` skips the prompt) |
| Apply migrations | `make migrate` (`cd backend && uv run alembic upgrade head`) |
| Sample data | `make seed` (idempotent) |
| Rescore open incidents after a rules change | `make recompute` (restart the api and worker first) |
| Loosen the merge timing test on a slow machine | `PERF_MS_LIMIT=300 uv run pytest tests/merge/test_merge_performance.py` (default 100 ms; the index check stays strict) |
| All tests | `make test` |
| Backend tests | `cd backend && uv run pytest` |
| One backend test | `cd backend && uv run pytest tests/test_queue_claim.py::test_claim_leases_jobs_to_the_worker` |
| Frontend tests | `cd frontend && npm test` |
| One frontend test | `cd frontend && npx vitest run src/lib/api.test.ts -t "<test name>"` |
| Lint | `make lint` (ruff check, ruff format --check, mypy strict, eslint, `npm run build`) |
| Format | `make fmt` |
| Frontend dev server | `cd frontend && npm run dev` (proxies `/api` to `localhost:8000`; dispatcher pages are `/dispatch`, `/dispatch/incident?id=`, `/dispatch/work-order?id=`, and `/dispatch?incident=<id>` selects an incident) |
| Worker by hand | `cd backend && uv run python -m app.worker.main` |
| Eval dataset steps | `make evals-template`, `make evals-photos PHOTOS=<dir>`, `make evals-import`, `make evals-version`, `make evals-validate` (guide: `evals/dataset/README.md`) |
| Record the replay cache (live Gemini; resumable, exit 3 at the daily budget) | `make evals-record` (`MAX_CALLS=N` stops early) |
| Run the evals on the recorded cache | `make evals-run SPLIT=dev` (or `test`, `all`) |
| Tune the merge thresholds (dev split only; writes a file, never edits settings) | `make evals-tune` (`GRID=small` for a quick check) |
| Rewrite the README results table from `evals/results` (CI runs the check) | `make evals-report` (`CHECK=1` only compares, exit 1 with a diff) |
| The eval baseline gate and the storm tests (skipped by plain `pytest`) | `make test-evals` |
| Replay the 500-report storm with a worker kill, on a fresh `triage_storm_eval` | `make storm` (`REPORTS=`, `DURATION=` override; small run by hand: `cd backend && uv run python -m app.storm run --reports 50 --duration 1m`) |

## Code layout

- **Backend layering:** router (`app/api/routers/`) → manager (`app/managers/`) → repository (`app/repositories/`) or queue (`app/queue/`). Routers stay thin; FastAPI wiring lives in `app/api/deps.py`. Pipeline code depends on the `Queue` protocol in `app/queue/base.py`, never on `PostgresQueue` directly.
- **Migrations are hand-written** in `backend/migrations/versions/` (autogenerate can't express the partial, GIST and HNSW indexes, the trigger or the view). The ORM models in `app/models/` mirror them, and `tests/test_model_drift.py` fails if the two disagree. A schema change means a new migration plus the matching model change.
- **Migrations never import from `app`.** A migration must not change when app code does, so copy any constant it needs (0001 hard-codes its extension list). `tests/test_migration_imports.py` enforces this.
- **Managers return their own result types** (dataclasses in `app/domain/` or `app/managers/`), never API schemas. Routers map them to the Pydantic models in `app/api/schemas/` (for example `HealthResponse.from_report`).
- **`make up` starts db, api and the extraction worker.** Live extraction needs `GEMINI_API_KEY` in `.env`; `EXTRACTION_MODE=replay` needs no key and never calls a model.
- **Tests never call model APIs.** They use fake providers, and `pytest-socket` (in `pyproject.toml` addopts) blocks every connection that isn't to localhost.
- **Shared backend pieces have one owner each:** `app/rate_limit.py` (one `get_rate_limiter()` for every bucket), `app/media/store.py` (`MediaStore`), `app/domain/content_hash.py` (the only content hash; Feature 9 imports it), `app/queue/topics.py`.
- **Merging:** `app/merge/` is pure decision logic (no session). `SpatialMergeManager` (`app/managers/merge_manager.py`) owns the R1 locks (type advisory lock, then incident rows in ID order, then `expected_version`), writes events and `merge_blocks`, recalculates cached fields and calls priority once per operation. Extraction tests use `StandaloneMergeManager` from `tests/extraction/fakes.py`, so same-text reports don't merge there.
- **Dispatcher actions (Feature 7):** `GET /api/v1/incident?id=` reads the detail (following `merged_into_id` up to 10 steps) through `IncidentDetailManager`. Split, undo, close and reopen go through `IncidentActionManager` (`app/managers/incident_action_manager.py`), the only code that commits a dispatcher action: split and undo delegate to `SpatialMergeManager`; close and reopen take the incident row lock, check `expected_version`, bump `version` and write a `status_change` event. Work-order events never bump `incidents.version`. Photos are served only through `GET /api/v1/report/photo` behind dispatcher login; there is no public `/media` route. Feature 8 plugs its summary into `WorkOrderSummaryReader` (`get_work_order_reader` in `app/api/deps.py`).
- **Work orders (Feature 8):** `WorkOrderManager` (`app/managers/work_order_manager.py`) drafts, updates, refreshes, approves and rejects; the router is `app/api/routers/work_orders.py`. Crew, equipment and safety notes come from `app/work_orders/rules.yaml`, checked at startup like the ranking rules (a bad file or prompt version stops the api). The description is Gemini or the template (`app/work_orders/description.py`): the model is used only when `WORK_ORDER_USE_LLM` is on, a key is set, extraction isn't paused and the shared daily budget allows it, keeping `WORK_ORDER_LLM_RESERVE` calls for reports (`GeminiUsageRepository` sums `report_extractions` and `work_order_llm_calls`). The model is never called while a lock is held: draft and refresh read, write the description, then lock and save. Approve and refresh lock the incident, then the order. A draft is stale when the incident's `version` differs from `incident_version` or the incident isn't open; staleness is computed on read, never stored. Migration 0009 has one active draft per incident (a partial unique index).
- **Dispatcher POSTs require JSON:** every POST a dispatcher session can call takes `dependencies=[JsonBodyDep]` (`app/api/deps.py`) and returns 415 `UNSUPPORTED_MEDIA_TYPE` for any other content type, which closes the no-preflight cross-site route. `tests/test_incident_api_csrf.py` fails if a new POST route lacks it; the multipart `/reports` intake is the only exception. The frontend's `postJson` always sends `application/json`.
- **Ranking:** rules live in `backend/app/priority/rules.yaml` and are checked at startup (a bad file stops the api, the worker and `recompute`). Scoring in `app/priority/` is pure. Unclassified incidents score as needs review; NULL only means a row from before Feature 6, so run `make recompute` once after deploying it and after any rules change.
- **Low confidence (D9):** an extraction below `EXTRACTION_MIN_CONFIDENCE` places its report as unclassified and is never merged by type. `app/repositories/shared_sql.py` holds the one view stub and the one current-extraction ordering.
- **Test database:** tests use `TEST_DATABASE_URL` (default `triage_test`), which `tests/conftest.py` drops, re-creates and migrates once per run and truncates between tests. The run refuses to start unless that database's name ends in `_test` and differs from `DATABASE_URL`'s.
- **Evals (Feature 9):** code in `backend/app/evals/`, data in the root `evals/` (`dataset/` is committed, `cache/` holds the recorded JSONL replay cache, `runs/` is scratch and ignored). The tools reach the system only through intake (with `SIMULATOR_TOKEN`), `build_worker` and their own repositories, each on a throwaway database whose name must end in `_eval` (`app/db/maintenance.py` checks it). Only `evals record` ever calls a model. The storm (`app/storm/`) starts its own api and workers as subprocesses on `triage_storm_eval`, in replay mode with no API key, and checks 0 lost, 0 duplicates, 0 failed, accepted = stored and the candidate cap never firing; `generate.py`, `checks.py` and `types.py` are pure. `dataset.py`, `metrics.py`, `results.py`, `photos.py`, `validate.py` and `sheet.py` are pure, which `tests/test_layer_imports.py` enforces. In replay mode the worker reads the database first, then the JSONL cache, and a miss fails the job at once (`REPLAY_CACHE_MISS`); the worker won't start without `REPLAY_CACHE_DIR`.
- **README results:** the table between `<!-- results:start -->` and `<!-- results:end -->` is generated, never hand-edited: `app/evals/readme.py` (pure) renders it and `app/evals/report.py` finds the committed baseline, `all`-split and 500-report storm files. A row with no file reads "not measured", and a target never appears as a value. `docs/demo-script.md` is the video script.
- **Ports:** the compose database listens on host port **5435**, not 5432. The API is on 8000. Both bind to 127.0.0.1 only.

## What this is

A 4-week portfolio prototype (about 15 hours a week). A resident submits a damage report from a phone (photo, text, GPS). An agent extracts the damage type, severity and hazards; the location comes from GPS, a map pin or the photo's EXIF. Duplicate reports merge into incidents, and rules rank them on a live map. A dispatcher approves or rejects a drafted work order.

Scope is limited to one town, non-emergency damage and four damage types: fallen tree, flooding, road damage, downed line or pole. All reports are made up. This is not an emergency dispatch system. Don't build 911 or emergency dispatch features: the only emergency element is a disclaimer that tells people to call 911 (a static notice, plus a banner when extraction flags `people_in_danger`). Don't use real resident data.

## Planned architecture

```
Report form → FastAPI intake → Queue → LangGraph agent (extract + locate) → Merge and rank → Live map
                                                                                          → Work order (human approves)
```

- **Frontend:** React, TypeScript and MapLibre, with OpenFreeMap tiles (no API key).
- **Backend:** Python, FastAPI and LangGraph (the extraction graph), calling Gemini through `google-genai`. LangChain is not a dependency.
- **Database:** Postgres with PostGIS (spatial merging) and pgvector (similarity merging). Docker locally (Supabase only if the hosted demo comes back).
- **Queue (decided):** pipeline code talks only to a small queue interface, implemented on Postgres (`FOR UPDATE SKIP LOCKED`) everywhere, including the hosted demo. The Kafka adapter was cut (D12); the interface stays, so it could come back. Processing must be idempotent by report ID, because a report can be delivered more than once.
- **Models:** Gemini API free tier (`gemini-3.5-flash-lite`, and `gemini-embedding-001` at 768 dimensions). The Ollama fallback and voice notes were cut (D12).
- **Evals:** pytest and the `evals` tools, later run in GitHub Actions in replay mode (Feature 11). LangSmith tracing was cut (D12).
- **Hosting:** none for now (D14): the demo runs on a laptop, and a phone reaches it through a Cloudflare Quick Tunnel (browser geolocation needs HTTPS). `.planning/plans/ship.md` keeps the Render and Supabase plan for later.

## Design constraints that span multiple components

- **$0 total cost.** Don't add AWS, Mapbox, paid model APIs, or anything that needs billing turned on.
- **The model extracts, rules rank.** Priority is rule-based and must output human-readable reasons, for example "road blocked". The LLM produces structured fields such as type, severity and hazards. It does not choose the rank.
- **Every merge is reversible (decided design):**
  - `reports` never change after insert.
  - `incidents` are groupings whose centroid, type and priority are cached and recalculated from their active reports.
  - Membership lives in `incident_reports`, with `added_by_event_id` and `removed_by_event_id`; soft-delete a link, never overwrite it.
  - Every change is a row in `incident_events` (`create | merge | split | undo`, with an `actor` and the `evidence` behind the merge: distance, similarity, time gap).
  - Undo is a split of exactly the reports that merge brought in, which avoids ordering problems.
  - Undo and split also write `merge_blocks` pairs. The auto-merger must exclude these pairs, or it will re-merge them on the next nearby report.
- **Model outputs go in `report_extractions`, never on `reports`.** There is one row per model run, never changed, recording the model, prompt version and a 768-dimension embedding. The current extraction is the newest succeeded row. Only compare embeddings that share the same `embedding_model`. This table is also the storm-replay cache.
- **Nothing is dispatched without human approval.** Work orders are drafts until the dispatcher approves them.
- **The storm replay uses saved model outputs.** The storm simulator (500 reports) must replay cached extraction results rather than calling the Gemini API, which has low daily limits. A replay must lose 0 reports.

## Evaluation targets

These are measured against about 100 hand-labeled, made-up reports. They are targets, not results, so report only measured numbers.

| Measure | Target |
| --- | --- |
| Merge precision / recall | ≥ 90% / ≥ 80% |
| Damage type accuracy | ≥ 85% |
| Urgent incidents in the top 10 | 9 of 10 |
| Median location error with GPS | < 50 m |
| Lost reports in a 500-report replay | 0 |

## Priorities if time runs short

Voice notes, landmark-based location, Kafka, the Ollama fallback and LangSmith tracing are already cut (D12), and so is the hosted demo for now (D14). What goes next, in order, is listed in `.planning/plans/week-4.md`. Crew routing, text message intake and multiple towns are out of scope for now.
