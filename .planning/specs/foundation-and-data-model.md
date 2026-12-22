# Spec: foundation-and-data-model

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 1)

---

## Problem

Every later feature (intake, extraction, merging, ranking, the map, evals) needs the same database, schema and queue. If these are improvised feature by feature, the two must-have guarantees fail: no lost reports, and merges that can be undone. They have to exist, and be tested, before any product feature is built.

## Goal

From a fresh clone, these commands produce a working local environment:

```
docker compose up -d
cd backend && uv run alembic upgrade head
```

That environment has:
- the full schema below, with its invariants enforced in the database;
- a tested Postgres queue behind a queue interface;
- `GET /api/v1/health` reporting the database, extensions and queue as healthy;
- a frontend skeleton that builds.

## User Stories

- As the **developer**, I can bring up the whole stack with one command and reset it just as easily, so each later feature starts from a known state.
- As the **extraction worker** (a later feature), I can claim a job without another worker processing it at the same time, and any job I crash on is retried automatically.
- As the **dispatcher** (a later feature), I can trust that every submitted report is accounted for: processed, waiting, or visibly failed.

## Requirements

### Must have
1. **Repo layout:** `backend/` (Python 3.12, uv, FastAPI, SQLAlchemy 2 + Alembic, GeoAlchemy2, pgvector-python, pydantic-settings, pytest, ruff, mypy) and `frontend/` (React, TypeScript, Vite, npm, Vitest + Testing Library, ESLint, MapLibre installed but not yet used).
2. **Docker Compose** with services `db` (custom `db/Dockerfile`: `postgis/postgis:16` plus pgvector), `api` and `worker`. The worker can start as a stub.
3. **First Alembic migration:** enables the `uuid-ossp`, `postgis` and `vector` extensions; creates one shared `update_updated_at()` trigger function; creates every table in the Data Model section.
4. **Queue interface** (a Python `Protocol`) with a `PostgresQueue` implementation. The rules for leases, retries and failure are under *Queue behavior* below.
5. **Enqueue in the same transaction:** a report and its queue job can be written in one database transaction, so a report can never be stored without its job.
6. **Settings** come from environment variables through pydantic-settings. `.env.example` lists them all. Queue timings are settings, not literals.
7. **`GET /api/v1/health` endpoint** (see API Changes).
8. **Python enums** for every status and type value, matching the database `CHECK` constraints.
9. **Test setup:** pytest runs against a real Postgres in Docker, using a separate test database that is migrated once per session and truncated between tests.
10. **Lint, format and type-check commands** pass on the skeleton: `ruff check`, `ruff format --check`, `mypy`, `npm run lint`, `npm run build`.

### Nice to have
- A `Makefile` or `justfile` with `up`, `down`, `reset`, `migrate`, `test` and `lint`.
- A `seed` script that inserts a few sample reports and incidents for UI work.
- pre-commit hooks for ruff and ESLint.

### Out of scope
- Any report form, extraction, merging, ranking or map logic. Those are Features 2–7.
- The Kafka adapter (Feature 10). The interface just mustn't rule it out.
- CI pipelines and hosting (Feature 11).
- Authentication.
- A table for voice note transcripts (Feature 12 adds it).

---

## Data Model

**Conventions:**
- UUID primary keys using `uuid_generate_v4()`.
- `TEXT` for strings, `TIMESTAMPTZ` for times (UTC).
- `JSONB` for flexible data.
- No foreign keys or cascades. Relationships are checked in application code.
- Partial indexes on active rows.
- Allowed values are enforced with `CHECK` constraints that mirror the Python enums.

**Deliberate exceptions to the standard columns:** `reports`, `report_extractions` and `incident_events` are never changed after insert, so they have no `updated_at`. `report_extractions` and `incident_events` are also never deleted, so they have no `deleted_at`.

### `reports`: never changed after insert
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| client_submission_id | TEXT NOT NULL | Generated on the phone. Unique among non-deleted rows, so a retried upload doesn't create a duplicate report. |
| source | TEXT NOT NULL | `resident` \| `simulator` \| `eval` |
| text | TEXT | nullable |
| photo_key | TEXT | Storage key. Nullable. |
| audio_key | TEXT | Nullable. Used by Feature 12. |
| location | geography(Point, 4326) | Nullable: a report may have only a landmark description. |
| location_accuracy_m | DOUBLE PRECISION | Accuracy the phone reports for its GPS position. |
| location_source | TEXT NOT NULL | `gps` \| `exif` \| `manual` \| `landmark` \| `none` |
| content_hash | TEXT NOT NULL | SHA-256 of the normalized text plus the photo bytes plus the audio bytes. Written by intake. It's the replay cache key (contracts R5). Indexed. |
| photo_taken_at | TIMESTAMPTZ | EXIF capture time (Feature 2). |
| submitted_at | TIMESTAMPTZ NOT NULL | Phone's clock. Kept for display only. |
| received_at | TIMESTAMPTZ NOT NULL | Time used by all logic. Equals `created_at`, except for simulator or eval reports that send `simulated_received_at` (contracts R3). |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | Server's clock. Used for all logic. |
| deleted_at | TIMESTAMPTZ | Lets test data be removed. |

Check: the report must have at least one of `text`, `photo_key` or `audio_key`.

Indexes:
- `idx_reports_client_submission_id_unique` on `client_submission_id` WHERE `deleted_at IS NULL`
- GIST `idx_reports_location` WHERE `deleted_at IS NULL`

### `report_extractions`: one row per model run, never changed
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| report_id | UUID NOT NULL | |
| status | TEXT NOT NULL | `succeeded` \| `failed` |
| model | TEXT NOT NULL | For example `gemini-2.5-flash` or `ollama/llama3.2-vision` |
| prompt_version | TEXT NOT NULL | |
| damage_type | TEXT | `fallen_tree` \| `flooding` \| `road_damage` \| `downed_line`. Nullable when the run failed. |
| severity | TEXT | `low` \| `medium` \| `high` |
| hazards | JSONB NOT NULL DEFAULT '{}' | For example `{"road_blocked": true}` |
| raw_output | JSONB | Full model response, used for replay and debugging. |
| embedding | vector(768) | |
| embedding_model | TEXT | Embeddings are only compared with others from the same model. |
| error | TEXT | |
| latency_ms | INTEGER | |
| source_extraction_id | UUID | Set when this row was copied from the cache rather than produced by a model call (Feature 3). |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

The current extraction for a report is its newest row with `status = 'succeeded'`.

Indexes:
- `idx_report_extractions_report_id` on (`report_id`, `created_at` DESC)
- HNSW `idx_report_extractions_embedding` using `vector_cosine_ops`

### `incidents`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| status | TEXT NOT NULL | `open` \| `merged` \| `closed` |
| merged_into_id | UUID | Set only when `status = merged` (enforced by a check). |
| damage_type | TEXT | Cached, recalculated from active reports. |
| centroid | geography(Point, 4326) | Cached. |
| radius_m | DOUBLE PRECISION | Cached. Drives the uncertainty circle on the map. |
| priority | INTEGER | Cached. Feature 6. |
| priority_reasons | JSONB NOT NULL DEFAULT '[]' | Cached. |
| report_count | INTEGER NOT NULL DEFAULT 0 | Cached. |
| version | INTEGER NOT NULL DEFAULT 1 | Increased by every change to membership or status. Dispatcher actions send `expected_version` and get 409 on a mismatch (Feature 7). |
| closed_reason | TEXT | |
| created_at, updated_at, deleted_at | TIMESTAMPTZ | `updated_at` is set by the trigger. |

Indexes:
- GIST `idx_incidents_centroid_open` WHERE `status = 'open' AND deleted_at IS NULL`
- `idx_incidents_priority_open` on `priority` DESC with the same filter

### `incident_events`: append-only history
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| incident_id | UUID NOT NULL | |
| kind | TEXT NOT NULL | `create` \| `merge` \| `split` \| `undo` \| `status_change` \| `work_order_drafted` \| `work_order_approved` \| `work_order_rejected` |
| actor | TEXT NOT NULL | `system` \| `dispatcher` |
| reverses_event_id | UUID | Set for `undo`. |
| evidence | JSONB NOT NULL DEFAULT '{}' | For example `{"distance_m": 34, "similarity": 0.91, "time_gap_s": 420}` |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

Index: `idx_incident_events_incident_id` on (`incident_id`, `created_at`)

### `incident_reports`: which report belongs to which incident
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| report_id | UUID NOT NULL | |
| incident_id | UUID NOT NULL | |
| added_by_event_id | UUID NOT NULL | |
| removed_by_event_id | UUID | Set together with `deleted_at`. |
| created_at, updated_at, deleted_at | TIMESTAMPTZ | |

Invariant: a report is in at most one active incident. This is enforced by `idx_incident_reports_report_id_unique` on `report_id` WHERE `deleted_at IS NULL`.

Index: `idx_incident_reports_incident_id_active` on `incident_id` WHERE `deleted_at IS NULL`

### `merge_blocks`: pairs that must not be merged
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| report_a_id, report_b_id | UUID NOT NULL | Always stored with `report_a_id < report_b_id` (enforced by a check), so each pair has one form. |
| created_by_event_id | UUID NOT NULL | |
| created_at, updated_at, deleted_at | TIMESTAMPTZ | |

Index: `idx_merge_blocks_pair_unique` on (`report_a_id`, `report_b_id`) WHERE `deleted_at IS NULL`

### View `report_effective_locations`
Columns: `report_id`, `location`, `accuracy_m`, `source`. In this feature it is just `reports.location`, `location_accuracy_m` and `location_source` for non-deleted reports. Feature 13 replaces the definition to add geocodes. Every feature reads locations through this view (contracts R4).

### `queue_jobs`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| topic | TEXT NOT NULL | For example `extract_report` |
| payload | JSONB NOT NULL | |
| dedupe_key | TEXT NOT NULL | For example the report ID. |
| status | TEXT NOT NULL | `pending` \| `processing` \| `done` \| `failed` |
| attempts | INTEGER NOT NULL DEFAULT 0 | |
| max_attempts | INTEGER NOT NULL | Taken from settings when the job is added. |
| run_at | TIMESTAMPTZ NOT NULL DEFAULT now() | Earliest time the job may run. Used for backoff. |
| locked_until | TIMESTAMPTZ | When the current lease expires. |
| locked_by | TEXT | Worker ID. |
| last_error | TEXT | |
| created_at, updated_at | TIMESTAMPTZ | Jobs are never deleted. `done` and `failed` rows are the audit trail for "0 lost reports". |

Indexes:
- `idx_queue_jobs_topic_dedupe_key_unique` on (`topic`, `dedupe_key`)
- `idx_queue_jobs_claimable` on (`topic`, `run_at`) WHERE `status IN ('pending', 'processing')`

---

## Queue behavior

```python
class Queue(Protocol):
    def enqueue(self, session, topic: str, payload: dict, dedupe_key: str) -> UUID: ...  # same-transaction; no-op on duplicate dedupe_key
    def claim(self, topic: str, worker_id: str, limit: int) -> list[Job]: ...
    def complete(self, job_id: UUID, worker_id: str) -> None: ...
    def fail(self, job_id: UUID, worker_id: str, error: str) -> None: ...
    def stats(self) -> dict[str, int]: ...  # counts by status
```

- **Claim:** a single `UPDATE ... WHERE id IN (SELECT ... FOR UPDATE SKIP LOCKED LIMIT n)`. A job is claimable when it is `pending` with `run_at <= now()`, or `processing` with `locked_until < now()` (an expired lease). Claiming sets `processing`, `locked_until = now() + lease`, `locked_by` and `attempts = attempts + 1`, all in that one statement.
- **Database clock only:** all time comparisons use the database's `now()`, never the worker's clock, so clock differences between processes can't cause two workers to hold one job.
- **Complete or fail:** these only succeed if `locked_by` still matches the calling worker. If the lease expired and another worker took over, a late `complete` from the first worker has no effect.
- **Fail:** if `attempts < max_attempts`, the job goes back to `pending` with `run_at = now() + backoff(attempts)`. Otherwise it becomes `failed`.
- **Defaults:** lease 60 s, 5 attempts, exponential backoff starting at 2 s and capped at 60 s. All three are settings.
- **Polling:** workers check for jobs every second. `LISTEN/NOTIFY` isn't used because it doesn't work through Supabase's transaction pooler.
- **Kafka (Feature 10):** `enqueue` writes the job row in the caller's transaction, so this table can later serve as the outbox that a Kafka relay reads from. Nothing in this feature depends on Kafka.

---

## API Changes

`GET /api/v1/health`. JSON uses snake_case.

```json
200 OK
{
  "status": "ok",
  "database": "ok",
  "extensions": { "postgis": "3.4", "vector": "0.7" },
  "queue": { "pending": 0, "processing": 0, "done": 12, "failed": 0 }
}
```

If the database is unreachable or an extension is missing, it returns `503` with `"status": "degraded"` and names the failing part, for example `"extensions": {"vector": "missing"}`.

## UI Changes

The frontend is a skeleton only: a Vite + React + TypeScript app showing a placeholder page that calls `/api/v1/health` and displays the result. Real screens come in Features 2 and 4.

---

## Edge Cases

1. **Two workers claim at the same moment.** `SKIP LOCKED` gives each job to exactly one of them.
2. **A worker crashes mid-job.** The lease expires and another worker reclaims the job. The `attempts` count still goes up, so a job that always crashes the worker eventually becomes `failed` instead of looping forever.
3. **A slow worker finishes after its lease expired.** Its `complete` call is ignored because `locked_by` no longer matches, so the job isn't marked done twice and no other worker's result is overwritten.
4. **The same report is added to the queue twice** (for example, the phone retries an upload). The unique `(topic, dedupe_key)` index makes the second call do nothing.
5. **A job keeps failing.** After `max_attempts` it becomes `failed`, keeps its `last_error`, and appears in the `stats()` counts. It is never deleted.
6. **Code tries to put a report into a second active incident.** The unique partial index rejects it.
7. **A merge block is written as (b, a).** Application code puts the pair in order before inserting, and the check constraint rejects anything out of order.
8. **Embeddings from different models.** Each extraction records `embedding_model`, so similarity queries can filter on it. Mixing models is a bug the schema lets you avoid.
9. **The phone's clock is wrong.** `submitted_at` is shown but never used in logic. All ordering and time windows use `received_at` (the server's time, except for simulated reports).
10. **Migrations run twice, or against an existing database.** Alembic tracks which have run, and the extensions are created with `CREATE EXTENSION IF NOT EXISTS`.
11. **The pgvector extension is missing,** for example someone used the plain PostGIS image. The migration fails with a clear error and `/health` reports `"vector": "missing"`.

---

## Testing Criteria

### Happy path
- `alembic upgrade head` on an empty database creates every table, index, check and trigger. `alembic downgrade base` removes them all.
- `enqueue` → `claim` → `complete` moves a job `pending → processing → done`.
- A report and its job written in one transaction appear together. If the transaction rolls back, neither exists.
- `/api/v1/health` returns 200 with the extension versions and queue counts.
- `updated_at` changes when an `incidents` row is updated.
- The frontend skeleton builds and its placeholder page renders the health result (Vitest).

### Edge cases
- Two worker threads claim at once: every job is processed exactly once.
- An expired lease is reclaimed, and the original worker's late `complete` is ignored.
- `fail` retries with growing delays, then marks the job `failed` after `max_attempts`.
- A duplicate `dedupe_key` adds no second job.
- Inserting a second active `incident_reports` row for the same report fails. After the first is soft-deleted, inserting succeeds.
- A `merge_blocks` row with `report_a_id > report_b_id` is rejected.
- A report with no text, photo or audio is rejected.
- `/health` returns 503 when the database is down.

---

## Dependencies

- Docker Desktop, uv, Node 20 or newer.
- No earlier features: this is the first.
- Features 2–13 depend on this one.

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (fresh clone → migrated schema, a passing `/health`, a passing test suite)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] Standard columns, with the exceptions for never-changed tables explained
- [x] Column types correct (TEXT, TIMESTAMPTZ, UUID, JSONB, geography, vector)
- [x] Soft delete strategy defined for each table
- [x] Endpoint naming follows `/api/v1/...`, with a response example, in snake_case JSON
- [x] 11 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed
