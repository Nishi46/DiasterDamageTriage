# Plan: extraction-worker

> **Reconciled by the lead (2026-12-22), binding over the text below:**
> - **Migrations:** Feature 2 adds none, so this feature's migrations are **0005** (`gemini_calls`, indexes; `down_revision = "0004"`) and **0006** (`system_flags`; `down_revision = "0005"`). Feature 4's index migration is 0007.
> - **Placeholder priority is NULL** with empty reasons until Feature 6, never 0.
> - **Pause semantics:** `extraction_pause` is set only when jobs are really postponed (Gemini budget exhausted and no Ollama reachable), and a `daily_budget` pause always has `resumes_at` (next 00:00 UTC). The `reason` is a code; the client maps it to copy.


**Spec**: .planning/specs/extraction-worker.md
**Epic**: disaster-damage-triage (Feature 3)
**Created**: 2026-12-22
**Status**: draft
**Mode**: backend only (no UI; Feature 4 shows the paused banner and unclassified incidents)

The spec and `.planning/specs/_shared-contracts.md` are binding. Where they differ, the contracts' cross-spec resolutions win: **R5** (replay cache: `EXTRACTION_MODE`, lookup order, `REPLAY_CACHE_MISS`), **R7** (`extraction_paused`, `reason`, `resumes_at`), **R4** (locations only through `report_effective_locations`) and **D3** (`llama3.2-vision`), **D6** (English-only prompt v1), **D7** (`people_in_danger` never ranks).

This plan builds on the code as it exists after Feature 1, not on what the spec guessed. The main differences:
- the worker is sync, with threads;
- the entry point is `python -m app.worker.main`;
- repositories take a `Session` in their constructor;
- `PostgresQueue` uses the database's `now()` everywhere;
- `content_hash`, `source_extraction_id` and the 768-dimension HNSW column already exist in migration 0002.

---

## Interfaces other features depend on (stated up front)

### `extract_report` job (Feature 2 enqueues it)
- **Topic:** `extract_report` (the constant `EXTRACT_REPORT_TOPIC` in `app/queue/topics.py`, from the intake plan's task 11; the worker imports it)
- **`dedupe_key`:** `str(report_id)`
- **Payload:** exactly `{"report_id": "<uuid as a string>"}`. Nothing else goes in it. The worker loads everything else from `reports`, so the payload can never disagree with the stored report.
- Enqueued with `Queue.enqueue(session, ...)` in the same transaction as the `reports` insert (Feature 2, requirement 10; the intake plan's task 13). Feature 1 already tests this.
- **Confirmed by `plan-intake`** (`.planning/plans/report-intake.md`, section "Contract for Features 3 and 9").
- An unreadable payload (missing key, not a UUID) fails the job with `INVALID_PAYLOAD`. A `report_id` with no row fails it with `REPORT_NOT_FOUND`.

### Where the pause state lives (Feature 4 reads it)
- It lives **in the database**, because the worker runs as a separate process from the API.
- Migration 0006 adds the table `system_flags` (`key` TEXT unique, `value` JSONB, `updated_at`). The worker upserts the key `extraction_pause`.
- **Read it through** `ExtractionPauseRepository(session).current() -> ExtractionPause` (`app/repositories/extraction_pause_repository.py`).
- `ExtractionPause` is a frozen dataclass in `app/domain/extraction_pause.py`, with three fields:
  - `paused: bool`
  - `reason: ExtractionPauseReason | None`, where `ExtractionPauseReason` is a `StrEnum` of `daily_budget` or `rate_limit`
  - `resumes_at: datetime | None` (UTC)
- **The state expires on its own.** `current()` returns `paused=False` once `resumes_at` is in the past, compared with the database's `now()`. So a worker that dies while paused never leaves the banner stuck.
- `PostgresQueue.stats()` doesn't change; it stays `dict[str, int]`. Feature 4's stream builds the `queue.stats` payload from the counts plus `extraction_paused`, `reason` and `resumes_at` (ISO 8601 with a `Z`, or null).
- `plan-livemap` was told this directly.

### What sets the pause
The pause is set only when the budget guard blocks Gemini **and** no fallback can take the call. Ollama is either not configured (the hosted demo) or unreachable. In that case:
- the job is **deferred**: it goes back to `pending` with `run_at = resumes_at` and the attempt refunded, so it isn't failed and doesn't burn an attempt;
- the pause row is set;
- the worker stops claiming until `resumes_at`.

The two reasons resume at different times:
- `daily_budget` resumes at the next UTC midnight. The ship spec's banner reads "Extraction paused: daily model limit reached".
- `rate_limit` resumes when the oldest Gemini call in the last 60 s ages out.

A Gemini 429, 5xx error or timeout with no fallback available is **not** a pause. It fails the attempt with `NO_MODEL_AVAILABLE`, and the queue reschedules it with its normal backoff. Nothing sleeps in-process.

---

## Architecture decisions made while planning

| Decision | Alternative | Why |
|---|---|---|
| **Sync worker with a thread pool of `WORKER_CONCURRENCY` (default 2)** | asyncio tasks (the spec) | Feature 1 chose sync SQLAlchemy and a sync `Queue`. LangGraph's `invoke` is sync. Threads avoid mixing event loops with sync sessions, and each job uses its own session. |
| **The queue calls (`complete`/`fail`/`defer`) live in the worker's handler, not in graph nodes** | `persist_and_place` and `fail_attempt` call the queue (the spec) | The graph and the manager return a result type. The handler maps it to one queue call after the transaction commits. This keeps the manager testable without a queue and matches "managers return their own result types". |
| **Direct SDK clients (`google-genai`, `httpx` for Ollama) behind our own `VisionModel` and `Embedder` protocols; LangGraph orchestrates; `langsmith` traces** | LangChain chat-model wrappers (`ChatGoogleGenerativeAI`, `ChatOllama`) | The fallback rules depend on telling 429, 5xx, timeout, 400 and safety-block apart exactly. The wrappers retry internally and blur those errors. Our own adapters turn off SDK retries and map errors precisely. LangGraph still runs the graph, and LangSmith still traces it. |
| **New `report_extractions.gemini_calls` column (migration 0005); the budget guard sums it** | count rows with `model LIKE 'gemini%' AND source_extraction_id IS NULL` (the spec) | The spec's count misses repair calls (up to 2 calls per row). It also wrongly counts JSONL replay rows, which have a null `source_extraction_id` and a Gemini `model` (R5). A per-row call count is exact for everything committed. |
| **Partial unique index on succeeded extractions: `(report_id, prompt_version, embedding_model) NULLS NOT DISTINCT WHERE status = 'succeeded'`** | rely on the `check_cache` read (the spec) | A read-then-insert check races when a late worker overlaps a re-run. With the index, the loser's transaction fails and rolls back, and the loser reports `ALREADY_DONE`. That gives one extraction per prompt version and embedding model, guaranteed by the database. |
| **Lease heartbeat (`LeaseKeeper` thread calls `Queue.heartbeat` every `QUEUE_LEASE_S / 3`)** | raise the lease to cover the worst case (Gemini 30 s + Ollama 120 s + repair + embed) | A long lease makes crash recovery slow, which hurts Feature 9's kill-worker chaos run. Heartbeats keep the 60 s lease. When a heartbeat fails, the run stops before its next side effect. |
| **`Queue` gains `defer(job_id, worker_id, run_at, reason)` and `heartbeat(job_id, worker_id) -> bool`** | fail the job when the budget blocks | Failing would burn all 5 attempts within about 2 minutes, then mark every report unclassified. The ship spec wants budget-blocked jobs postponed to midnight instead. Feature 10's Kafka adapter must implement both methods (see Spec issues). |
| **`raw_output` on succeeded rows is exactly the validated `ExtractionOutput` object** | the output plus the model's raw text (the spec) | Feature 4 reads `raw_output->>'people_in_danger'` at the top level. The raw text is only useful when validation fails, so failed rows store `{"raw_text", "validation_errors"}` instead. |
| **The JSONL replay cache is consulted only in replay mode** | in live mode too | `evals record` runs in live mode to create those files. If live mode read them, recording would only copy old answers. The database cache still applies in both modes (the spec). |
| **The cache key matches the stored `embedding_model` name** (for example `gemini-embedding-001`) rather than the provider label | `EMBEDDING_PROVIDER` | It's the same key as R5's `EMBEDDING_PROVIDER`, made precise. Changing the embedding model within a provider also invalidates the cache, which keeps Feature 5's same-model comparison honest. |
| **A copied row's `source_extraction_id` points at the root original** (it follows the copy chain once) | point at whichever row was hit | Audits and Feature 9's per-model accuracy see one original per answer, never a chain of copies. |
| **Failed attempts with no model call store `model = 'none'`** | a nullable `model` | `model` is `NOT NULL` in 0002. `'none'` is explicit, and the budget sum ignores it because `gemini_calls = 0`. |
| **Two migrations (0005, 0006), not one** | a single 0005 | Each stays a small, separately reviewable commit with its model change, and the drift test stays green at every commit. **Feature 2 adds no migration** (R8 put its columns in 0002), so 0005's `down_revision` is `"0004"` and 0006's is `"0005"`. (Settled by the lead: 0004 → 0005 → 0006, then Feature 4's 0007.) |
| **Prompt files carry a SHA-256 registry checked by a test** | trust people to bump `PROMPT_VERSION` | Editing `v1.md` without bumping the version would silently serve stale cached answers. The test fails until the version is bumped or the hash is updated on purpose. |
| **Gemini embeddings are L2-normalised after truncation to 768** | store them as returned | Google's docs say embeddings truncated below 3072 dimensions aren't normalised. Cosine distance doesn't care, but Feature 5 and Feature 9 may compare raw dot products. |

---

## Components

| Component | Layer | Purpose |
|---|---|---|
| `Settings` additions | Config | Extraction mode, prompt version, Gemini and Ollama settings, budget, embedding provider, timeouts, concurrency, LangSmith, replay cache directory. Removes the unused `WORKER_BATCH_SIZE`. |
| Enums `ExtractionMode`, `EmbeddingProvider`, `WaterDepth`, `ExtractionErrorCode`, `ExtractionPauseReason` | Domain | `StrEnum`s. |
| `ExtractionOutput`, `Hazards` | Domain (Pydantic) | The extraction contract, strict (`extra="forbid"`). Also exports the JSON schema sent to both providers. |
| Prompt loader | Extraction | Loads `prompts/<version>.md`, checks the hash registry, and renders the request (text, transcript, allowed enum values, photo). |
| `VisionModel`, `Embedder` protocols, plus typed errors (`ModelRateLimited`, `ModelUnavailable`, `ModelRequestRejected`, `ModelSafetyBlocked`, `EmbeddingFailed`) | Extraction (service interface) | The provider contract. |
| `GeminiVisionModel`, `GeminiEmbedder` | Service | `google-genai` with structured output and SDK retries off; maps errors. |
| `OllamaVisionModel`, `OllamaEmbedder` | Service | `httpx` against `/api/chat` (with the `format` schema and base64 images) and `/api/embed`. |
| `BudgetGuard` | Pure logic | Decides from a `GeminiUsage` snapshot whether Gemini is allowed, and when it resumes. |
| `ModelRouter` | Service | Budget check → Gemini → fallback to Ollama by the spec's rules. Raises `ExtractionDeferred` or `NoModelAvailable`. Counts Gemini calls. |
| `StructuredExtractor` | Service | Validate, and repair once. Returns an `ExtractionAttempt`. |
| `ReplayCache` | Service | Reads the JSONL files in `REPLAY_CACHE_DIR` into an in-memory index keyed by `content_hash`. |
| `ReportInputLoader`, `TranscriptReader` (null version until Feature 12) | Service | Photo bytes through Feature 2's `MediaStore.get` (`app/media/store.py`) plus a Pillow check (`PHOTO_UNREADABLE`); text and transcript. |
| `ExtractionRepository` | Repository | Loads report input, cache lookups, inserts succeeded and failed rows, Gemini usage, the current extraction. |
| `ExtractionPauseRepository` | Repository | `current`, `set_paused`, `clear` on `system_flags`. |
| `IncidentRepository` | Repository | Active link for a report, the effective location (from the view), and inserts for incidents, events and links. Feature 5 extends it. |
| `IncidentPipeline`, `MergeManager`, `PriorityManager` protocols, `PlacementResult` | Domain | The hand-off from the spec. |
| `DefaultIncidentPipeline`, `StandaloneMergeManager`, `NoopPriorityManager` | Manager | Placeholder placement and priority. Features 5 and 6 replace them through dependency injection. |
| Extraction graph | Extraction (LangGraph) | `StateGraph` wiring: `load_report → check_cache → copy_cached | build_prompt → call_model (validate/repair) → embed → persist_and_place`, plus `fail_attempt`. |
| `ExtractionManager` | Manager | Runs the graph and owns the transactions (persist plus place; failed row plus final-failure placement). Returns an `ExtractionResult`. |
| `PostgresQueue.defer`, `PostgresQueue.heartbeat` | Queue | Postpone without spending an attempt; extend a lease that's still held. |
| `LeaseKeeper` | Worker | A background heartbeat that sets `lease_lost`. |
| `ExtractReportHandler` | Worker | Parses the payload → manager → exactly one queue call. |
| `Worker` loop and wiring | Process | Thread pool, claims as many jobs as it has free slots, skips claiming while paused, builds providers from settings, checks settings at startup. |
| Tracing helper | Extraction | `tracing_context(enabled=live and LANGSMITH_TRACING)`, plus tags and metadata. |

## File locations (new)

| File | Location | Purpose |
|---|---|---|
| `0005_extraction_worker.py`, `0006_system_flags.py` | `backend/migrations/versions/` | `gemini_calls`, the unique and budget indexes; the `system_flags` table. |
| `system_flags.py` | `backend/app/models/` | `SystemFlag` model. |
| `__init__.py`, `schema.py`, `prompts.py`, `budget.py`, `model_router.py`, `structured.py`, `replay_cache.py`, `inputs.py`, `graph.py`, `tracing.py` | `backend/app/extraction/` | The extraction core. |
| `v1.md` | `backend/app/extraction/prompts/` | Prompt v1 (English only, D6). |
| `__init__.py`, `base.py`, `gemini.py`, `ollama.py` | `backend/app/extraction/providers/` | The provider protocol and adapters. |
| `extraction_pause.py`, `placement.py` | `backend/app/domain/` | The pause dataclass; the placement protocols and `PlacementResult`. |
| `extraction_repository.py`, `extraction_pause_repository.py`, `incident_repository.py` | `backend/app/repositories/` | Repositories. |
| `incident_pipeline.py`, `extraction_manager.py` | `backend/app/managers/` | Placeholder pipeline; the extraction manager and `ExtractionResult`. |
| `handlers.py`, `lease.py`, `wiring.py` | `backend/app/worker/` | Handler, lease keeper, composition root. |
| `smoke_extraction.py` (should-have) | `backend/app/scripts/` | Manual real-model smoke run, never in CI. |
| `fakes.py` and `test_*.py` | `backend/tests/extraction/` | Fake providers and the extraction-core tests. |
| `gemini/*.json`, `ollama/*.json`, `replay/extractions-fake-v1.jsonl`, `photos/tiny.jpg`, `photos/corrupt.jpg` | `backend/tests/fixtures/` | Recorded provider responses and the replay fixture. |

## Files to change

| File | What changes | Why |
|---|---|---|
| `backend/pyproject.toml`, `backend/uv.lock` | Adds `langgraph`, `langsmith`, `google-genai` (pinned minor version) and `httpx` (moved from dev to main); adds `pytest-socket` to dev, with `--allow-hosts=127.0.0.1,::1,localhost` in `addopts` | Graph, tracing and providers. The socket block proves no test reaches a model API. |
| `backend/app/config.py`, `backend/tests/test_config.py`, `.env.example` | New settings and startup checks; removes `WORKER_BATCH_SIZE` | See task 2. |
| `backend/app/domain/enums.py`, `backend/tests/test_enums.py` | New enums | See task 3. |
| `backend/app/models/reports.py`, `backend/app/models/__init__.py` | `gemini_calls`, the unique index, the budget index; registers `SystemFlag` | Keeps the models in step with the migrations (drift test). |
| `backend/tests/test_migrations.py` | Adds `system_flags` to the expected table list | Round-trip test. |
| `backend/app/queue/base.py`, `backend/app/queue/postgres.py` | Adds `defer` and `heartbeat` | Pause and lease keeping. |
| `backend/app/worker/main.py` | Replaces the `NO_HANDLER` stub with the real loop | This feature turns the worker on. |
| `backend/tests/test_worker_stub.py` | Its fake gets two stub methods (task 26), then it's deleted and replaced by `test_worker.py` (task 27) | The stub behaviour is retired. |
| `docker-compose.yml`, `Makefile` | The worker starts by default (the `stub-worker` profile is removed); env file, `OLLAMA_URL`, `extra_hosts`, a read-only `evals` mount; drops `up-stub-worker` | The worker has a handler now. |
| `CLAUDE.md`, `README.md`, `.planning/epics/disaster-damage-triage.md` | Worker on by default; extraction settings and commands; Ollama setup on a Mac; Feature 3 status | Docs stay true. |

---

## Tasks

Each task is one commit, touches at most 3 files (two stated exceptions), and writes its tests first. No test calls a real model API: providers are fakes or recorded fixtures, and `pytest-socket` blocks every non-localhost connection.

### Phase 1: Settings, schema and dependencies

| # | Task | Files | Test |
|---|---|---|---|
| 1 | Dependencies and the network block: `langgraph`, `langsmith`, `google-genai`, `httpx` (to main); `pytest-socket` (dev) with `--allow-hosts=127.0.0.1,::1,localhost`; mypy overrides only if a package lacks types | `backend/pyproject.toml`, `backend/uv.lock`, `backend/tests/test_network_blocked.py` | Connecting to `generativelanguage.googleapis.com:443` raises `SocketBlockedError`; the existing suite still passes (its database is localhost) |
| 2 | Settings, as listed below, plus checks: live mode needs `GEMINI_API_KEY` or `OLLAMA_URL`; `EMBEDDING_PROVIDER=gemini` in live mode needs the key; `EMBEDDING_PROVIDER=ollama` needs `OLLAMA_URL`; replay mode needs neither. A derived `embedding_model` property gives `gemini-embedding-001` or `ollama/nomic-embed-text`. Removes `worker_batch_size`. | `backend/app/config.py`, `backend/tests/test_config.py`, `.env.example` | Defaults load; each invalid combination fails with a message naming the setting; replay with no keys is valid; `embedding_model` is derived correctly |
| 3 | Enums: `ExtractionMode` (`live`, `replay`), `EmbeddingProvider` (`gemini`, `ollama`), `WaterDepth` (`none`, `shallow`, `deep`), `ExtractionPauseReason` (`daily_budget`, `rate_limit`), `ExtractionErrorCode` (`INVALID_PAYLOAD`, `REPORT_NOT_FOUND`, `PHOTO_UNREADABLE`, `REPLAY_CACHE_MISS`, `NO_MODEL_AVAILABLE`, `MODEL_REQUEST_REJECTED`, `SAFETY_BLOCKED`, `INVALID_OUTPUT`, `EMBEDDING_FAILED`, `EMBEDDING_DIMENSION_MISMATCH`) | `backend/app/domain/enums.py`, `backend/tests/test_enums.py` | Exact value lists |
| 4 | Migration 0005 and model: `report_extractions.gemini_calls INTEGER NOT NULL DEFAULT 0` with `CHECK (gemini_calls >= 0)`; `idx_report_extractions_succeeded_unique` (unique, `NULLS NOT DISTINCT`, `WHERE status = 'succeeded'`); `idx_report_extractions_gemini_calls ON (created_at) WHERE gemini_calls > 0`. Copies no constants from `app` (the migration-imports rule). | `backend/migrations/versions/0005_extraction_worker.py`, `backend/app/models/reports.py`, `backend/tests/test_schema_extractions_0005.py` | A second succeeded row for the same `(report_id, prompt_version, embedding_model)` is rejected; a failed row next to it is allowed; a different prompt version is allowed; a negative `gemini_calls` is rejected; the drift test passes |
| 5 | Migration 0006 and model: `system_flags` (`id` UUID PK `uuid_generate_v4()`, `key` TEXT NOT NULL, `value` JSONB NOT NULL DEFAULT `'{}'`, `created_at`, `updated_at` with the shared `update_updated_at()` trigger; `idx_system_flags_key_unique`). **4 files:** the fourth is a one-line addition to the round-trip test's table list. | `backend/migrations/versions/0006_system_flags.py`, `backend/app/models/system_flags.py`, `backend/app/models/__init__.py`, `backend/tests/test_migrations.py` | A duplicate key is rejected; the trigger moves `updated_at`; the round trip and drift tests pass |

**Settings (task 2), with defaults:**
- `EXTRACTION_MODE=live`, `PROMPT_VERSION=v1`
- Gemini:
  - `GEMINI_API_KEY` (a `SecretStr`, optional)
  - `GEMINI_MODEL=gemini-2.5-flash`
  - `GEMINI_EMBEDDING_MODEL=gemini-embedding-001`
  - `GEMINI_DAILY_REQUEST_BUDGET=200`, `GEMINI_RPM=8`
  - `MODEL_TIMEOUT_S=30`
- Ollama:
  - `OLLAMA_URL` (optional)
  - `OLLAMA_VISION_MODEL=llama3.2-vision`
  - `OLLAMA_EMBEDDING_MODEL=nomic-embed-text`
  - `OLLAMA_TIMEOUT_S=120` (a cold model load on a laptop is slow)
- `EMBEDDING_PROVIDER=gemini`
- `WORKER_CONCURRENCY=2`
- Replay:
  - `REPLAY_CACHE_DIR=../evals/cache` (relative to `backend/`; `/evals/cache` in Compose)
  - `REPLAY_MODEL=gemini-2.5-flash` (which recorded model replay serves)
- LangSmith: `LANGSMITH_TRACING=false`, `LANGSMITH_API_KEY` (optional), `LANGSMITH_PROJECT=disaster-damage-triage`

### Phase 2: Extraction core, without a database

| # | Task | Files | Test |
|---|---|---|---|
| 6 | `ExtractionOutput` and `Hazards`: strict, using the `DamageType`, `Severity` and `WaterDepth` enums; `confidence` between 0 and 1; `summary` non-empty and at most 500 characters; `location_hint` optional. `provider_json_schema()` returns the schema with the keywords Gemini's `response_schema` rejects removed. | `backend/app/extraction/__init__.py`, `backend/app/extraction/schema.py`, `backend/tests/extraction/test_schema.py` | The contract example validates. Rejected: a damage type outside the enum (`house_fire`), confidence -0.1 or 1.2, `water_depth: "knee"`, an unknown extra key, a missing hazard. The schema round-trips into the JSON shape both providers accept. |
| 7 | Prompts: `v1.md` (English, D6; describes the four types, tells the model to give low confidence for non-damage photos or other damage types, and says `people_in_danger` is reported, not ranked). `load_prompt(version)`; `render(report_input) -> ModelRequest` with the text, transcript, allowed enum values and optional photo; `PROMPT_SHA256` registry. | `backend/app/extraction/prompts/v1.md`, `backend/app/extraction/prompts.py`, `backend/tests/extraction/test_prompts.py` | An unknown version fails at startup naming the version; changing `v1.md` without updating the registry fails the hash test; text-only and photo-only reports render; every enum value appears in the rendered prompt |
| 8 | Provider protocols and errors (`VisionModel.generate(request) -> ModelReply(text, model)`, `Embedder.embed(text) -> list[float]` plus `model_name`, and the typed errors, with `retry_after_s` on rate limits); scripted fakes (`FakeVisionModel` takes a list of replies or exceptions and records its calls; `FakeEmbedder` returns a deterministic 768-dimension vector per text and can be told to fail or return the wrong size) | `backend/app/extraction/providers/__init__.py`, `backend/app/extraction/providers/base.py`, `backend/tests/extraction/fakes.py` | Type-checked by mypy; exercised by tasks 12 onward |
| 9 | Gemini adapters: `generate` uses `response_mime_type=application/json` and `response_schema`, the `MODEL_TIMEOUT_S` timeout and SDK retries off. The error mapping is a pure function of SDK exceptions and responses: 429 or `RESOURCE_EXHAUSTED` → `ModelRateLimited` (reads `retryDelay`); 500, 502, 503, 504 or a timeout → `ModelUnavailable`; other 4xx → `ModelRequestRejected`; `finish_reason == SAFETY` or a blocked prompt → `ModelSafetyBlocked`. `GeminiEmbedder` uses `output_dimensionality=768` and L2-normalises. | `backend/app/extraction/providers/gemini.py`, `backend/tests/extraction/test_gemini_provider.py`, `backend/tests/fixtures/gemini/` (recorded JSON) | Each error class maps correctly, built from SDK exception objects with recorded bodies; a recorded success parses; the stub client receives the schema and timeout; embedding length is 768 and the norm is 1; a 3072-length reply raises `EmbeddingFailed(EMBEDDING_DIMENSION_MISMATCH)` |
| 10 | Ollama adapters on an injected `httpx.Client`: `/api/chat` with `format=<schema>`, base64 `images`, `stream=false` and the `OLLAMA_TIMEOUT_S` timeout; `/api/embed` with `nomic-embed-text`. A refused connection, a timeout or a 5xx → `ModelUnavailable`; a 404 for a model that isn't pulled → `ModelUnavailable` with a "run `ollama pull …`" message. Model names are recorded as `ollama/<name>`. | `backend/app/extraction/providers/ollama.py`, `backend/tests/extraction/test_ollama_provider.py`, `backend/tests/fixtures/ollama/` | `httpx.MockTransport` serves recorded replies; the request body carries `format`, the images and the model; error mapping; the embedding is 768 long |
| 11 | `BudgetGuard.check(usage) -> BudgetDecision(allowed, reason, resumes_at)`. `GeminiUsage` holds `calls_today`, `calls_last_minute`, `oldest_call_in_last_minute`, `next_utc_midnight` and `now`, all from the database clock. | `backend/app/extraction/budget.py`, `backend/tests/extraction/test_budget.py` | Under both limits → allowed; daily total ≥ budget → `daily_budget`, resuming at the next UTC midnight; per-minute ≥ `GEMINI_RPM` → `rate_limit`, resuming at oldest + 60 s; daily wins when both are reached |
| 12 | `ModelRouter.generate(request, prefer=None) -> RoutedReply(reply, gemini_calls)`, following the spec's fallback rules. It takes a `usage_provider: Callable[[], GeminiUsage]`, so it needs no database. With no Gemini key, it goes straight to Ollama. When the budget blocks and no fallback is available it raises `ExtractionDeferred(reason, resumes_at)`. When Gemini fails in a way that allows fallback and Ollama is unavailable it raises `NoModelAvailable` with both causes. | `backend/app/extraction/model_router.py`, `backend/tests/extraction/test_model_router.py` | Gemini OK → Gemini, `gemini_calls == 1`. A 429, a 503 or a timeout → Ollama answers and `model` is `ollama/llama3.2-vision`. Daily budget reached → Gemini is never called and Ollama answers. Per-minute limit reached → Ollama. A 400 → `ModelRequestRejected`, Ollama not called. A safety block → no fallback. A 429 with Ollama refusing connections → `NoModelAvailable`. Budget reached with no `OLLAMA_URL` → `ExtractionDeferred(daily_budget, midnight)`; the per-minute limit with no Ollama → `ExtractionDeferred(rate_limit, …)`. No key → Gemini never called. |
| 13 | `StructuredExtractor.extract(request) -> ExtractionAttempt(output, model, gemini_calls, latency_ms, repaired)`: parse the JSON and validate with `ExtractionOutput`; on failure, send one repair request with the validation errors to the **same provider that answered** (`prefer=`), still under the budget guard; a second failure raises `InvalidOutput(raw_text, errors, model, gemini_calls)`. | `backend/app/extraction/structured.py`, `backend/tests/extraction/test_structured.py` | Invalid JSON then valid → succeeds with `repaired=True` and 2 calls; `damage_type: "earthquake"` then valid → succeeds; invalid twice → `InvalidOutput` carrying the raw text, with exactly 2 calls (never 3); `gemini_calls` is summed across the original call and the repair |

### Phase 3: Persistence, queue and placement (needs Phase 1; runs alongside Phase 2)

| # | Task | Files | Test |
|---|---|---|---|
| 14 | `ExtractionRepository(session)`, with these methods: `load_report_input(report_id)` (text, keys, `content_hash`, soft-deleted flag); `succeeded_for_report(report_id, prompt_version, embedding_model)`; `succeeded_for_content(content_hash, prompt_version, embedding_model)` (joins `reports` on `content_hash`, newest first, and returns the root id); `insert_succeeded(...)`; `insert_failed(...)`; `gemini_usage(now from the database)`; `current_for_report(report_id)` (the newest succeeded row, which Feature 5 reuses). The repository never writes to `reports`. | `backend/app/repositories/extraction_repository.py`, `backend/tests/test_extraction_repository.py` | A cache hit by content across reports returns the **root** id when the hit is itself a copy; a different `embedding_model` or prompt version misses; `gemini_usage` sums `gemini_calls` today and in the last 60 s, ignoring copies and `model='none'` rows; a failed row stores an error and `latency_ms`; a duplicate succeeded insert raises `IntegrityError`; the `reports` row is unchanged after every method (compared before and after) |
| 15 | `ExtractionPause` and `ExtractionPauseRepository`: `current()` (expires on its own using the database's `now()`), `set_paused(reason, resumes_at)` (an upsert), `clear()` | `backend/app/domain/extraction_pause.py`, `backend/app/repositories/extraction_pause_repository.py`, `backend/tests/test_extraction_pause_repository.py` | No row → not paused; set → paused with reason and `resumes_at`; `resumes_at` in the past → not paused; clear → not paused; two `set_paused` calls leave one row |
| 16 | `PostgresQueue.defer(job_id, worker_id, run_at, reason)`, which only acts while the job is held, sets `pending`, `run_at`, `attempts = greatest(attempts - 1, 0)`, clears the lock and writes `last_error = reason`. `PostgresQueue.heartbeat(job_id, worker_id) -> bool`, which sets `locked_until = now() + lease` while the job is held. The protocol is updated in task 26. | `backend/app/queue/postgres.py`, `backend/tests/test_queue_defer_heartbeat.py` | Defer refunds the attempt and the job can't be claimed before `run_at`; a defer from a worker that no longer holds the job does nothing; heartbeat extends the lease; heartbeat after a reclaim returns `False` and changes nothing |
| 17 | Placement contracts and the incident repository: the `IncidentPipeline`, `MergeManager` and `PriorityManager` protocols and `PlacementResult`, exactly as in the spec. `IncidentRepository(session)` has: `active_link_for_report`; `effective_location(report_id)` (reads the **`report_effective_locations` view**, R4); `insert_incident`; `insert_event`; `insert_link`. | `backend/app/domain/placement.py`, `backend/app/repositories/incident_repository.py`, `backend/tests/test_incident_repository.py` | `effective_location` returns the location, accuracy and source from the view, and nothing for a no-location report; an active link is found and a soft-deleted one isn't; a second active link raises `IntegrityError` |
| 18 | `DefaultIncidentPipeline` (calls `merge.place`, then `priority.recalculate`, in the caller's transaction), `StandaloneMergeManager` (writes a `create` event with actor `system` and evidence `{"reason": "standalone_placeholder" \| "unclassified"}`, a new incident and a link; centroid from the view; radius `max(accuracy_m, 10)`; `damage_type` from the extraction or NULL; `report_count = 1`; `version = 1`) and `NoopPriorityManager` (`priority = NULL`, `priority_reasons = []`: "not ranked yet", per the lead's decision; never 0, which would show as a real Low score) | `backend/app/managers/incident_pipeline.py`, `backend/tests/test_incident_pipeline.py` | A classified report → an incident with the type, centroid and radius; a report with 4 m accuracy → radius 10; no location → centroid and radius NULL, still placed; `extraction_id=None` → `damage_type` NULL; already placed → `already_placed=True` and no new rows; `priority IS NULL` with `priority_reasons = []` for both classified and unclassified placements (`test_placeholder_priority_is_null_not_zero`) |

### Phase 4: Replay cache, graph and manager (needs Phases 2 and 3)

| # | Task | Files | Test |
|---|---|---|---|
| 19 | `ReplayCache.load(dir, prompt_version, model, embedding_model)`: reads every `extractions-*-<prompt_version>.jsonl`; keeps lines whose `model` equals `REPLAY_MODEL` and whose `embedding_model` matches; validates `output` with `ExtractionOutput` and checks the embedding is 768 long; `lookup(content_hash) -> CachedExtraction | None`. It reads Feature 9's line format: `content_hash`, `model`, `prompt_version`, `output`, `embedding`, `embedding_model`, `latency_ms`, `recorded_at`. | `backend/app/extraction/replay_cache.py`, `backend/tests/extraction/test_replay_cache.py`, `backend/tests/fixtures/replay/extractions-fake-v1.jsonl` | Hit and miss; lines for another model, prompt version or embedding model are ignored; a malformed line fails at load naming `file:line`; a missing directory in replay mode fails at startup; a 767-length embedding is rejected |
| 20 | `ReportInputLoader` (photo bytes through `MediaStore.get(photo_key)` from `app/media/store.py`; `MediaNotFound`, a Pillow `verify()` failure or any read error → `PhotoUnreadable`), the `TranscriptReader` protocol with `NullTranscriptReader` (Feature 12 adds the real one) and a `ReportInput` dataclass | `backend/app/extraction/inputs.py`, `backend/tests/extraction/test_inputs.py`, `backend/tests/fixtures/photos/` (`tiny.jpg`, `corrupt.jpg`) | A good photo loads; a corrupt file → `PhotoUnreadable`; `MediaNotFound` → `PhotoUnreadable`; a text-only report loads with no media call; the transcript is None until Feature 12. **Needs Feature 2's `MediaStore` protocol and `LocalMediaStore` (intake plan task 8).** Tests use a protocol-typed in-memory fake. |
| 21 | Graph wiring: an `ExtractionState` `TypedDict`; `build_graph(nodes) -> CompiledGraph` with conditional edges `check_cache → copy_cached | build_prompt | fail_attempt` (a replay miss), `call_model → embed | fail_attempt | deferred`, `embed → persist_and_place | fail_attempt`, plus the early-exit edge from `load_report`. Nodes are injected callables, so routing is tested without a database. | `backend/app/extraction/graph.py`, `backend/tests/extraction/test_graph_routing.py` | Stub nodes record the order of visits for each path: cache hit; live miss; replay miss → `fail_attempt` with the model node never visited; invalid → fail; deferred → end without `fail_attempt`; early exit (soft-deleted or already done) |
| 22 | `ExtractionManager.process(report_id, attempt, max_attempts, lease_lost) -> ExtractionResult(outcome, extraction_id, incident_id, error_code, error_message, deferred_until, pause_reason)`. Outcomes are `SUCCEEDED`, `ALREADY_DONE`, `SKIPPED_DELETED`, `FAILED`, `DEFERRED` and `LEASE_LOST`. It implements the nodes. `persist_and_place` is one transaction: insert the extraction, then `pipeline.place_report`, then commit. An `IntegrityError` rolls back and becomes `ALREADY_DONE`. After a successful Gemini call it clears the pause. | `backend/app/managers/extraction_manager.py`, `backend/tests/test_extraction_manager.py` | **Happy path** with fakes: one succeeded row with `prompt_version`, `model`, `embedding_model`, `latency_ms`, `gemini_calls=1`, a 768-length embedding and `raw_output` equal to the output object; one incident, a `create` event and a link. **Same report again** → `ALREADY_DONE`, 0 fake calls. **Another report with the same `content_hash`** → a copied row with `source_extraction_id` set, the original `model`, `gemini_calls=0` and 0 fake calls. |
| 23 | Failure and replay paths in the manager. `fail_attempt` is one transaction: insert the failed row (`error`, `latency_ms`, `gemini_calls`; `raw_output = {"raw_text", "validation_errors"}` when there was output). On the last attempt it also calls `place_report(extraction_id=None)`. Deferral calls `ExtractionPauseRepository.set_paused` and writes no failed row. | `backend/app/managers/extraction_manager.py`, `backend/tests/test_extraction_manager_failures.py` | Invalid twice → a failed row with `INVALID_OUTPUT`, `FAILED`, no incident. Same failure on the last attempt → a failed row **and** an unclassified incident (`damage_type IS NULL`), in one transaction. A 400 → a failed row with `MODEL_REQUEST_REJECTED`, Ollama not called. An embedding failure → `EMBEDDING_FAILED` and no succeeded row. A corrupt photo → `PHOTO_UNREADABLE`. Replay with a database hit → copy, 0 calls. Replay with a JSONL hit → a new row with `source_extraction_id` NULL and the recorded `model` and latency, 0 calls. Replay miss in both → `REPLAY_CACHE_MISS`, and the fake model and embedder are called 0 times. Budget reached with no Ollama → `DEFERRED` with `deferred_until` = the next UTC midnight, the pause row set, no failed row. A later successful Gemini call clears the pause. |
| 24 | Idempotency and concurrency tests | `backend/tests/test_extraction_idempotency.py` | **Delivered twice** (process run twice) → exactly one succeeded row and one active link; the second run makes 0 model calls. **Crash between commit and complete** (the job is left `processing`; its lease is expired by hand; the job is reclaimed and handled again) → still one row and one link. **Two workers at once** (two threads, the fake model waits on a `Barrier`, then both persist) → one succeeded row, one link, and one result is `ALREADY_DONE`. **Lease lost mid-run** (the fake model sets `lease_lost` during its call) → `LEASE_LOST`, and no extraction, incident or failed row is written. **Embedding provider changed** (rows exist for `gemini-embedding-001`; the run uses `ollama/nomic-embed-text`) → a new extraction, never reusing the old one. |

### Phase 5: Worker (needs 16, 22–24)

| # | Task | Files | Test |
|---|---|---|---|
| 25 | `LeaseKeeper(heartbeat: Callable[[], bool], interval_s)` as a context manager: a daemon thread calls `heartbeat` every `QUEUE_LEASE_S / 3`; on `False` or an exception it sets `lease_lost` and stops; it stops on exit | `backend/app/worker/lease.py`, `backend/tests/test_lease_keeper.py` | Beats while the work runs; a `False` sets `lost`; the thread has ended after exit; an exception counts as lost (logged) |
| 26 | `Queue` protocol gains `defer` and `heartbeat`. `ExtractReportHandler.handle(job)`: parses the payload; runs the manager inside a `LeaseKeeper`; maps the result to exactly one queue call. `SUCCEEDED`, `ALREADY_DONE` and `SKIPPED_DELETED` → `complete`. `FAILED` → `fail(job, "<CODE>: <message>")`. `DEFERRED` → `defer(job, deferred_until, reason)`. `LEASE_LOST` → no queue call. **4 files:** the fourth adds two stub methods to the old `StoppingQueue` double so mypy stays green until task 27 deletes it. | `backend/app/queue/base.py`, `backend/app/worker/handlers.py`, `backend/tests/test_extract_report_handler.py`, `backend/tests/test_worker_stub.py` | Against a recording fake queue: one call per outcome; a bad payload → `fail` with `INVALID_PAYLOAD`; a missing report → `REPORT_NOT_FOUND`; `LEASE_LOST` → no call; an unexpected exception in the manager → `fail` with the exception's class name, and the worker survives |
| 27 | Worker loop: a thread pool of `WORKER_CONCURRENCY`; each poll claims at most the number of free slots; in live mode it skips claiming while `ExtractionPauseRepository.current().paused`; logs the mode, prompt version and providers at startup; stops cleanly on SIGTERM (it waits for in-flight jobs up to `QUEUE_LEASE_S`); a topic with no handler is a **startup error** (the `NO_HANDLER` behaviour is retired). `Worker` stays runnable from a thread for Feature 11's `RUN_WORKER_IN_PROCESS`. | `backend/app/worker/main.py`, `backend/tests/test_worker.py`, `backend/tests/test_worker_stub.py` (deleted) | `claim` is never asked for more than the free slots; no claim while paused; claims resume after `resumes_at`; the stop flag ends the loop; a `SQLAlchemyError` during a poll is logged and the loop continues; an unknown topic fails at startup |
| 28 | Composition root `build_worker(settings)`: picks the providers (Gemini and/or Ollama, the embedder), `ReplayCache` (replay only), the pipeline (`DefaultIncidentPipeline(StandaloneMergeManager, NoopPriorityManager)`, which Features 5 and 6 swap here) and the queue | `backend/app/worker/wiring.py`, `backend/tests/test_worker_wiring.py` | Replay mode builds no model client and needs no key; live mode with neither a key nor `OLLAMA_URL` fails with a clear message (also covered by task 2); `EMBEDDING_PROVIDER=ollama` builds `OllamaEmbedder`; the placeholder pipeline is wired by default |
| 29 | Tracing: `extraction_tracing(settings, report_id, attempt)` wraps the graph call in `langsmith.tracing_context(enabled=mode == live and LANGSMITH_TRACING, project_name=…, tags=[…], metadata={report_id, prompt_version, mode})`; the `call_model` node adds `model` to its run metadata | `backend/app/extraction/tracing.py`, `backend/tests/extraction/test_tracing.py` | Replay mode → tracing disabled even when the `LANGSMITH_TRACING=true` environment variable is set; live mode with tracing on and the LangSmith host unreachable (blocked by `pytest-socket`) → the job still succeeds and the error is only logged |
| 30 | End-to-end worker tests on the real queue and database, with fake providers | `backend/tests/test_worker_e2e.py` | **Intake to done:** enqueue as Feature 2 does (report plus job in one transaction) → `run_once` → job `done`, extraction, incident. **Mini storm:** 50 fixture reports with a full JSONL cache in replay mode → 50 jobs `done`, 0 model and embedder calls. **Final failure:** the fake always returns invalid output and `max_attempts=2` → job `failed`, an unclassified incident, 2 failed rows. **Deferral:** budget seeded as used up, no Ollama → job `pending` with `run_at` at the next UTC midnight, `attempts` refunded, the pause visible through the repository, and the next poll claims nothing. **429 with no fallback:** → job `pending` with `run_at` moved forward by `backoff(1)`, `last_error` starting with `NO_MODEL_AVAILABLE`. |

### Phase 6: Running it and docs (needs 27–30)

| # | Task | Files | Test |
|---|---|---|---|
| 31 | Compose and Makefile: the worker starts by default (the profile is removed); `env_file: .env` (optional) for `GEMINI_API_KEY`; `OLLAMA_URL=http://host.docker.internal:11434` plus `extra_hosts: host.docker.internal:host-gateway`; `./evals:/evals:ro` with `REPLAY_CACHE_DIR=/evals/cache`; the shared `media` volume, which intake task 59 mounts on both api and worker, so `LocalMediaStore` can read the API's photos; `restart: on-failure`. Makefile drops `up-stub-worker`, and `down`/`reset` no longer name the profile. | `docker-compose.yml`, `Makefile` | `make up` starts db, api and worker. With `EXTRACTION_MODE=replay` and no key, the worker starts and logs the mode. With live mode and no key or Ollama, it exits with the settings error. |
| 32 | **(Should-have, cut first)** Real-model smoke script: `python -m app.scripts.smoke_extraction --provider gemini|ollama --photos <dir> --limit 5` prints each `ExtractionOutput` and its latency and writes `evals/smoke/<provider>-<date>.json` for Feature 9. Never collected by pytest. | `backend/app/scripts/smoke_extraction.py`, `README.md` (one paragraph) | Manual: 5 labeled photos through each provider |
| 33 | Docs: CLAUDE.md (worker on by default; extraction settings; "tests never call model APIs"; the replay mode command); README (getting a Gemini key in AI Studio; native Ollama on a Mac with `ollama pull llama3.2-vision nomic-embed-text`); epic Feature 3 → planned, linked to this plan | `CLAUDE.md`, `README.md`, `.planning/epics/disaster-damage-triage.md` | A fresh clone following the README sees a submitted report become an incident |

### Parallel vs sequential

| Parallel track | Tasks | Why |
|---|---|---|
| **A: extraction core (no database)** | 6, 7, 8 → 9, 10, 11 → 12 → 13; 19 after 6; 21 after 6 | Pure code against fakes and fixtures. 9 and 10 are independent of each other; 11 is independent of both. |
| **B: data and queue** | 4 → 5; then 14, 15, 16, 17 in parallel; 18 after 17 | Separate files. All need only the migrated schema. |
| **C: worker plumbing** | 25 (anytime after 1) | `LeaseKeeper` depends only on a callable. |
| **D: Feature 2 contact point** | 20 | Waits on Feature 2's `MediaStore` protocol (intake task 8). Can be stubbed with a protocol-typed fake to unblock 22. |

| Sequential | Depends on | Why |
|---|---|---|
| 1 → 2 → 3 | — | Everything reads settings and enums. |
| 4 → 5 | 3 | The migration chain: 0004 → 0005 → 0006 (Feature 2 adds no migration). |
| 12 → 13 | 8, 9, 10, 11 | The router composes providers and the guard. |
| 22 → 23 → 24 | 13, 14, 15, 18, 19, 20, 21 | One manager file; failure paths build on the happy path. |
| 26 → 27 → 28 → 29 → 30 | 16, 24, 25 | The handler needs the protocol methods; the loop needs the handler; end-to-end needs everything. |
| 31 → 33 | 30 | Turn the worker on only once the handler is proven; the docs describe what exists. |

**Feature 1 has shipped, so nothing here waits on it.** Feature 2 is needed only for task 20 (`MediaStore.get`, intake task 8), the topic constant (intake task 11; until then the literal `"extract_report"` from `Settings.worker_topic` works) and the real intake path. Tasks 22–30 insert reports through `tests/factories.py` and enqueue through `PostgresQueue`, so Feature 3 can be built and fully tested before Feature 2 merges.

---

## Testing plan, mapped to the spec

### Spec edge cases

| # | Spec edge case | Test (task) |
|---|---|---|
| 1 | Gemini 429 mid-storm → Ollama; Ollama also down → retry with backoff; daily budget spent → straight to Ollama | `test_model_router.py::test_429_falls_back_to_ollama`, `::test_429_with_ollama_down_raises_no_model_available`, `::test_daily_budget_spent_skips_gemini` (12); `test_worker_e2e.py::test_429_without_fallback_reschedules_with_backoff` (30) |
| 2 | Invalid JSON or a type outside the enum → one repair → fail → unclassified after the last attempt | `test_structured.py::test_invalid_json_then_valid_repair`, `::test_bad_enum_then_valid_repair`, `::test_invalid_twice_raises_after_two_calls` (13); `test_extraction_manager_failures.py::test_last_attempt_places_unclassified` (23); `test_worker_e2e.py::test_final_failure_marks_job_failed_with_unclassified_incident` (30) |
| 3 | Not damage at all → low confidence, still a valid type | `test_schema.py::test_low_confidence_is_valid` (6); `test_prompts.py::test_prompt_asks_for_low_confidence_on_non_damage` (7). Merge and priority behaviour belongs to Features 5 and 6. |
| 4 | Other damage (house fire), `people_in_danger` never ranks | `test_schema.py::test_house_fire_type_rejected` (6); `test_incident_pipeline.py::test_people_in_danger_does_not_change_priority` (18: priority stays NULL with no reasons) |
| 5 | Crash after commit, before `complete` | `test_extraction_idempotency.py::test_crash_between_commit_and_complete` (24) |
| 6 | Crash after the model call, before commit → one extra call | `test_extraction_idempotency.py::test_crash_before_commit_reruns_model_once` (24: the pipeline raises inside the transaction; the re-run makes exactly 1 more call; one row) |
| 7 | Two workers on the same report | `test_extraction_idempotency.py::test_two_workers_one_extraction_one_link` (24); `test_schema_extractions_0005.py::test_duplicate_succeeded_rejected` (4) |
| 8 | Replay with a missing cache entry | `test_extraction_manager_failures.py::test_replay_miss_makes_zero_model_calls` (23); `test_graph_routing.py::test_replay_miss_skips_model` (21) |
| 9 | Embedding provider changed | `test_extraction_idempotency.py::test_embedding_model_change_does_not_reuse` (24); `test_extraction_repository.py::test_cache_miss_on_other_embedding_model` (14) |
| 10 | Text-only or non-English report | `test_prompts.py::test_text_only_render` (7); `test_inputs.py::test_text_only_skips_media` (20). Non-English: v1 is English only (D6), so there is no test. |
| 11 | Very large or corrupt photo | `test_inputs.py::test_corrupt_photo_raises_unreadable` (20); `test_extraction_manager_failures.py::test_photo_unreadable_fails_attempt` (23) |
| 12 | LangSmith down | `test_tracing.py::test_unreachable_langsmith_never_fails_job` (29) |

### Spec testing criteria and the lead's required cases

| Criterion | Test (task) |
|---|---|
| Happy path: claim → extract → validate → embed → one transaction → `done` | 22, 30 (`test_intake_to_done`) |
| Row has `prompt_version`, `model`, `embedding_model`, `latency_ms`, a 768-length embedding | `test_extraction_manager.py::test_happy_path_row_fields` (22) |
| **Embedding is 768 long and `embedding_model` recorded** | 22 (above); `test_gemini_provider.py::test_embedding_dimension_mismatch` (9); 0002's existing `vector(768)` constraint test |
| Same `content_hash` → copied row, 0 calls | `test_extraction_manager.py::test_same_content_copies_with_zero_calls` (22) |
| Replay over 50 reports → 0 calls, all `done` | `test_worker_e2e.py::test_replay_mini_storm_zero_calls` (30) |
| 429, 5xx or timeout → Ollama, `model` records Ollama | 12 |
| **Provider fallback order** | `test_model_router.py` (12, every row) |
| Budget spent → Gemini never called | 12, 23 |
| **Budget guard pausing and resuming** | `test_budget.py` (11); `test_extraction_manager_failures.py::test_budget_spent_without_ollama_defers_and_pauses`, `::test_successful_gemini_call_clears_pause` (23); `test_extraction_pause_repository.py::test_expired_pause_reads_as_not_paused` (15); `test_worker.py::test_no_claim_while_paused`, `::test_claims_resume_after_resumes_at` (27); `test_worker_e2e.py::test_deferral_refunds_attempt_and_pauses` (30) |
| **429 reschedules through queue backoff, not sleeping** | `test_worker_e2e.py::test_429_without_fallback_reschedules_with_backoff` (30); no `time.sleep` anywhere in `app/extraction` (checked by a grep in task 30's test) |
| 400 → no fallback, failed row | 12, 23 |
| **Schema validation and repair** | 6, 13 |
| Invalid then valid → succeeds; invalid twice → failed row, retried | 13, 23 |
| Last attempt → unclassified incident, job `failed` | 23, 30 |
| **Replay-cache hit and miss (`REPLAY_CACHE_MISS`)** | 19, 23, 30 |
| **Idempotency: delivered twice → one extraction, no duplicate side effects** | `test_extraction_idempotency.py::test_delivered_twice` (24) |
| **Lease lost mid-run** | `test_extraction_idempotency.py::test_lease_lost_mid_run_writes_nothing` (24); `test_lease_keeper.py` (25); `test_queue_defer_heartbeat.py::test_heartbeat_after_reclaim_returns_false` (16) |
| Schema rejects a bad type, a confidence outside 0–1, an unknown `water_depth` | 6 |
| `reports` never changed | `test_extraction_repository.py::test_reports_row_untouched` (14) |
| Tests never call real model APIs | `test_network_blocked.py` (1); every provider test uses stubs, `MockTransport` or recorded fixtures |
| Real-model smoke test (manual) | 32 (should-have) |

**Layers covered:**
- data: 4, 5, 14, 15, 17
- queue: 16
- pure logic: 6, 7, 11, 13, 21
- services: 9, 10, 12, 19, 20
- managers: 18, 22–24
- worker: 25–30
- running it: 31

---

## Should-haves and cuts (in cut order)

1. **Task 32, the real-model smoke script.** Feature 9's `evals record` covers the same need later.
2. **The spec's nice-to-haves:** the `rerun` CLI and the `/health` `extraction_stats` section. Neither is planned. If `rerun` is built later, it must write to a separate eval database or JSONL, because the unique index allows one succeeded row per report, prompt version and embedding model.
3. **The `rate_limit` pause reason.** If time is short, defer on the per-minute limit without setting the banner. Only `daily_budget` is required by R7 and the ship spec.
4. **Voice transcripts** stay as `NullTranscriptReader` until Feature 12 (which is itself cut first).

---

## Gate 2

**Architecture**
- [x] Follows the existing patterns: worker → handler → manager → repositories, providers and pipeline; repositories take a `Session`; managers return their own result types (`ExtractionResult`, `PlacementResult`); no API schemas involved.
- [x] Each layer calls only the layer below. Providers (services) never touch the database. The manager owns the transactions. The handler owns the queue calls.
- [x] Pipeline code depends on the `Queue` protocol, never on `PostgresQueue`. `defer` and `heartbeat` are added to the protocol.
- [x] Migrations are hand-written, never import `app`, and have matching model changes (the drift test stays green per commit).
- [x] Binding rules kept:
  - model outputs only in `report_extractions`; `reports` never written (tested);
  - the model extracts and rules rank (`NoopPriorityManager` leaves `priority` NULL, "not ranked yet", until Feature 6's rules exist; `people_in_danger` adds no points);
  - $0: Gemini free tier, local Ollama, LangSmith optional and off in replay;
  - replay makes zero model calls (tested).
- [x] R4: placement reads location only through `report_effective_locations`.
- [x] R5: `EXTRACTION_MODE`; the cache key; the database first, then JSONL; `REPLAY_CACHE_MISS`.
- [x] R7: pause state in `system_flags`, read through a repository, expiring on its own.

**Task breakdown**
- [x] Every file to change is listed.
- [x] Every new file is listed with its location.
- [x] Each task is small: at most 3 files, with two stated 4-file exceptions (tasks 5 and 26, each with a one-line or two-line mechanical fourth file).
- [x] Dependencies are clear.
- [x] Parallel and sequential work are marked.

**Testing**
- [x] Data layer (4, 5, 14, 15, 17)
- [x] Business logic (6, 7, 11–13, 18, 21–24)
- [x] Integration (16, 26–30)
- [x] Every spec edge case is mapped to a named test.
- [x] No test needs secrets or network access; CI runs with no API keys.

---

## Decisions made without asking

- **Job payload is only `{"report_id"}`.** *Alternative:* include `content_hash` or keys. *Why:* one source of truth; the worker reads the row anyway.
- **The pause lives in a new `system_flags` table, written by the worker and expiring on its own.** *Alternatives:* in-process memory (the API can't see it); calculating it in the API from counts plus settings (the API can't know whether the worker has Ollama). *Why:* works across processes and can't get stuck.
- **`system_flags` has no `deleted_at`.** *Alternative:* soft delete per the user's schema rules. *Why:* it's overwritten operational state, like `queue_jobs`, not a record. Soft-deleting a flag has no meaning.
- **Budget-blocked jobs are deferred (attempt refunded) only when no fallback can take them; Gemini 429, 5xx and timeouts with no fallback fail with backoff.** *Alternative:* defer on every 429. *Why:* matches the lead's instruction and the spec's retry rule. The budget sits below the real quota, so real 429s should be rare.
- **`Queue.defer` and `Queue.heartbeat` are added to the shared protocol.** *Alternatives:* a longer lease; failing on budget. *Why:* see Architecture decisions.
- **`gemini_calls` column, unique succeeded index, budget index (0005); `system_flags` (0006).** *Why:* exact budget, database-level idempotency, the cross-process pause.
- **The repair goes to the provider that answered.** *Alternative:* restart the fallback chain. *Why:* avoids paying for a Gemini call that would be rate-limited again, and keeps one model per row.
- **The worker uses threads, not asyncio.** *Why:* the sync stack from Feature 1.
- **Permanent errors (400, replay miss, unreadable photo) still go through the normal retries.** *Alternative:* a permanent-failure flag on `Queue.fail`. *Why:* keeps the protocol small. A 400 costs at most 5 wasted calls and should never happen. A replay miss costs nothing.
- **`REPLAY_MODEL` picks which recorded model replay serves** when the JSONL files hold several. *Why:* deterministic, with no filename parsing (`ollama/…` names contain a slash).
- **Copies keep the original's `latency_ms`**, and Feature 9 filters copies by `source_extraction_id`. *Why:* Feature 9's spec says replay writes the "recorded latency".
- **Report input is read from `extraction_repository.py`, not a shared `ReportRepository`.** *Why:* avoids a file collision with Feature 2, which is being built in parallel. Move it if Feature 2's `ReportRepository` exists when this is built.
- **The entry point stays `python -m app.worker.main`.** *Why:* it already exists and is documented.
- **Placeholder priority is NULL, not 0 (the lead's decision, 2026-12-22).** It overrides the spec's `priority = 0`. *Why:* NULL is the designed "not ranked yet" state. A 0 would show a real-looking "0 · Low" score that no rule produced.
- **`MediaNotFound` goes through the normal retries as `PHOTO_UNREADABLE`.** The intake planner suggested treating it as permanent. *Why:* it makes no model calls, so retrying costs nothing. It also covers a media volume that is mounted late. The final attempt places the report as unclassified, as for any other failure.

## Spec issues found

1. **The budget guard's behaviour conflicts across documents.**
   - The extraction spec says a spent budget sends every call to Ollama and never postpones.
   - R7 and the ship spec say jobs are postponed to midnight and the map shows a banner.
   - *Resolved in this plan:* postpone only when no fallback is available (hosted demo: no Ollama); otherwise use Ollama.
   - The extraction spec should say so.
2. **Setting names disagree:**
   - `GEMINI_DAILY_CALL_BUDGET` (ship) vs `GEMINI_DAILY_REQUEST_BUDGET` (extraction spec; this plan uses it);
   - `EXTRACTOR` (ship, Feature 9) vs `EXTRACTION_MODE` (R5);
   - `PHOTO_STORE` (ship) vs `MEDIA_STORE` (R9).

   The ship spec needs updating.
3. **Budget counting by rows is wrong twice over.** It misses repair calls, and it counts JSONL-imported replay rows: R5 gives them a null `source_extraction_id` and a Gemini `model`, so the spec's `source_extraction_id IS NULL` filter counts them as calls. Replaced by the `gemini_calls` column.
4. **`raw_output` = "output plus the model's raw text" (spec) conflicts with Feature 4** reading `raw_output->>'people_in_danger'` at the top level. This plan stores exactly the output object on succeeded rows.
5. **`MediaStore` in the spec has no way to read bytes** (only `put`, `get_url`, `delete`). *Resolved:* the intake plan adds `get(key) -> bytes` and `MediaNotFound` in `app/media/store.py`. `SupabaseMediaStore.get` (intake task 24) is Feature 2's first cut and may move to Feature 11. Until it exists, a hosted worker can't read photos.
6. **The intake spec never defines the `extract_report` payload.** *Resolved:* this plan and the intake plan state the same payload.
7. **The spec's idempotency relies on a read-then-insert check** (`check_cache` for this `report_id`), which races. A unique index has been added.
8. **A 60 s lease vs model calls of up to 30 s (Gemini) plus 120 s (Ollama) plus a repair plus an embedding.** The spec doesn't address it. Handled by heartbeats.
9. **Feature 10 (Kafka) must implement `defer` and `heartbeat`.** Kafka has no native per-message delay: `defer` needs a delay topic or re-publishing with a not-before header, and `heartbeat` maps to the consumer's poll interval. Feature 10's spec should take this on, or Feature 10 is cut, as already planned if week 3 slips.
10. **Spec text that doesn't match the code:**
    - `python -m app.worker` vs the existing `python -m app.worker.main`;
    - "asyncio tasks" vs the sync stack;
    - queue calls inside graph nodes.

    All are resolved above.
11. **Feature 9's spec asks for an `Extractor` interface with live and replay versions.** Under R5, replay is the cache path inside this graph, chosen by `EXTRACTION_MODE`, and there's no separate class. Feature 9 should rely on `EXTRACTION_MODE=replay` and the JSONL line format in task 19.
12. **Content hash parity.** The contracts and the intake spec say the hash is taken "after shrinking the photo". The intake plan instead hashes the **uploaded** photo bytes, so a Pillow upgrade can't change every hash. The function is `app/domain/content_hash.py::content_hash(text, photo, audio)`, with a golden test vector. Feature 9's loader must import it and hash the original photo files. R5's wording ("after shrinking") should be corrected to match. This feature only reads `reports.content_hash`, so it isn't affected.
13. **An unclassified placement on the final failure, racing a late successful run** (only possible if a lease is lost at exactly that moment), leaves a succeeded extraction on an unclassified incident. Feature 5's recalculation from active reports' current extractions fixes it on the next change. The placeholder doesn't.
14. **`load_report`'s early exit** requires an active link *and* a succeeded extraction. A manually re-enqueued report that was placed unclassified would re-extract and then get `already_placed`, staying unclassified. Re-classifying is not in v1. Note it for Feature 7 or later.
15. **Small mismatches:**
    - The spec wanted `idx_reports_content_hash` partial (`WHERE deleted_at IS NULL`); 0002 built it as a full index. Harmless, and cache hits from soft-deleted reports are fine.
    - The hosted "Replay storm" button (D5) needs `evals/cache` inside the Render image. That belongs to Feature 11's Dockerfile.
16. **The spec's `NoopPriorityManager` sets `priority = 0`.** The lead decided on NULL, because the live-map spec's edge case 6 treats NULL as "not ranked yet". The extraction spec's *Hand-off* section should say NULL.

## Risks

- **Gemini free-tier limits change, sometimes sharply.**
  - Daily request limits for Flash models have been cut more than once. The default `GEMINI_DAILY_REQUEST_BUDGET=200` may be above today's real limit.
  - Before the first live run, check the rate-limit page in AI Studio and set the budget to about 80% of the current daily limit, and `GEMINI_RPM` below the per-minute limit.
  - `gemini-embedding-001` has its own quota, which the guard does not track.
  - Free-tier prompts may be used by Google to improve its products. All reports are made up (CLAUDE.md), so this is acceptable, but never send real resident data.
- **Ollama on an Apple Silicon Mac.**
  - Docker on macOS has no GPU passthrough, so Ollama must run **natively** (Metal). The containerised worker reaches it at `host.docker.internal:11434`.
  - `llama3.2-vision` (11B) needs about 8 GB of RAM (D3). On a 16 GB Mac running Docker, Postgres and a browser, expect memory pressure and 10–60 s per image, worse on a cold load. Hence `OLLAMA_TIMEOUT_S=120` and the heartbeat.
  - Without Ollama, live mode depends only on Gemini, and a spent budget pauses extraction.
- **The <10 s median target** is plausible with Gemini (one call plus one embedding). It can't be met on the Ollama fallback. It's measured manually, never claimed.
- **Budget overshoot under concurrency.** The guard checks before the call and counts after the commit, so it can overshoot by up to `WORKER_CONCURRENCY` × the number of worker processes (2 by default). Calls lost in a crash before commit aren't counted. Both are covered by the defaults being below the real limits.
- **LangGraph and `google-genai` typing under strict mypy.** Their public types have churned. Pin minor versions in task 1; if a stub gap appears, add a narrow mypy override for that module only, never a blanket `ignore_errors`.
- **SDK error shapes.** The Gemini error mapping (task 9) depends on `google-genai` exception attributes. The recorded fixtures pin today's shapes, and a pinned SDK version keeps them stable.
- **`pytest-socket` with hostnames.** If `--allow-hosts=localhost` resolves inconsistently in CI, list the database's IP explicitly. The CI database is a localhost service.
- **Render's 512 MB (Feature 11).** Importing LangGraph and `google-genai` into the API process with `RUN_WORKER_IN_PROCESS` adds memory. Measure it when Feature 11 is built; concurrency 1 there.

## What Features 4, 5 and 9 can rely on

**Feature 4 (live map):**
- Every placement writes an `incident_events` row (`create`, actor `system`) in the same transaction as the incident and its link, so the stream's cursor sees it.
- Every incident the worker places has `priority IS NULL` and `priority_reasons = []` until Feature 6 ("not ranked yet"; never 0). Unclassified incidents also have `damage_type IS NULL`.
- The pause comes from `ExtractionPauseRepository.current()`: `paused`, `reason` (`daily_budget` | `rate_limit`) and `resumes_at`. It expires on its own.
- `raw_output` on succeeded rows is exactly the extraction object, so `raw_output->>'people_in_danger'` and `->>'summary'` work.

**Feature 5 (merging):**
- "Current extraction" = `ExtractionRepository.current_for_report` (the newest succeeded row).
- At most one succeeded row exists per `(report_id, prompt_version, embedding_model)`, enforced by the unique index.
- Every succeeded row written by the worker has `damage_type`, `severity`, `hazards`, `raw_output.confidence`, a 768-length embedding (Gemini's L2-normalised) and `embedding_model`.
- Copies carry `source_extraction_id` and identical embeddings.
- Placement goes through `MergeManager.place(session, report_id, extraction_id | None) -> PlacementResult`, called inside the worker's transaction. Swap `StandaloneMergeManager` in `app/worker/wiring.py`.
- The worker takes no locks itself, so R1's order (type lock, then incident rows) is entirely Feature 5's.
- `IntegrityError` from the unique active-link index is already handled as `ALREADY_DONE`.

**Feature 9 (evals and storm):**
- `EXTRACTION_MODE=replay` makes zero model and embedder calls (tested). A miss fails with `REPLAY_CACHE_MISS` in `queue_jobs.last_error` and a failed extraction row.
- The JSONL line format read is exactly Feature 9's (task 19), filtered by `PROMPT_VERSION`, `REPLAY_MODEL` and the deployment's `embedding_model`.
- JSONL hits write rows with `source_extraction_id` NULL, the recorded `model` and the recorded `latency_ms`. Database hits write rows with `source_extraction_id` set.
- Replay never traces to LangSmith.
- A killed worker's jobs are reclaimed when their lease expires (60 s, kept short by heartbeats), and re-runs write nothing new. Feature 9 can lower `QUEUE_LEASE_S` for chaos runs, since replay has no long calls.
- In live mode (used by `evals record`), the JSONL files are never read, so recording always produces fresh outputs.
