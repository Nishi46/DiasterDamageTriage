# Spec: extraction-worker

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 3)

---

## Problem

A stored report is just a photo, some free text and a GPS point. A dispatcher can't rank or deduplicate that. Something has to turn each report into structured facts (damage type, severity, hazards) and an embedding, reliably, within the Gemini free-tier limits, and without the storm replay using up those limits.

## Goal

- Every report added to the queue ends up in exactly one of two states: placed in an incident with a stored extraction, or visibly unclassified after its final failed attempt. None are lost or processed twice.
- The worker handles one live report from claim to incident in under 10 s at median when using Gemini.
- In replay mode, a 500-report storm completes with **zero model calls**.
- Damage type accuracy on the eval set is measured by Feature 9 (target ≥ 85%). This feature has to produce output the evals can score.

## User Stories

- As the **dispatcher**, I see a submitted photo become a typed, severity-rated pin within seconds, without having to read every report myself.
- As the **developer**, I can replay a 500-report storm as often as I like without using any of the free-tier quota.
- As the **developer**, I can change the prompt, re-run it over the eval set, and compare accuracy between prompt versions and between Gemini and Ollama.

## Requirements

### Must have
1. **Worker process** `python -m app.worker`. It claims `extract_report` jobs through the `Queue` interface from Feature 1, runs `WORKER_CONCURRENCY` jobs at once (default 2, using asyncio tasks), and checks the queue every second.
2. **A LangGraph graph** with the nodes under *Graph* below.
3. **Gemini as the main model, Ollama as the fallback.** The fallback rules are under *Model calls and fallback*.
4. **Versioned prompts.** Prompts are files in `backend/app/extraction/prompts/` (for example `v1.md`). The active version comes from the `PROMPT_VERSION` setting and is saved on every extraction.
5. **Output validation.** A Pydantic `ExtractionOutput` model enforces the extraction contract exactly. If the model's output doesn't match, the model gets one repair attempt (the validation error is sent back to it). If it still fails, that attempt counts as failed.
6. **Embeddings.** 768-dimension embeddings from a single provider fixed per deployment (`EMBEDDING_PROVIDER`), with no per-report fallback.
7. **A content-hash cache and replay mode** (see *Cache and replay*).
8. **Safe to run twice.** Re-running a job never creates a second extraction for the same prompt version, nor a second incident placement.
9. **Hand-off to placement in one transaction:** the `IncidentPipeline` interface is called in the same transaction that saves the extraction (see *Hand-off*).
10. **Final-failure fallback:** on the last attempt, a report that still can't be extracted is placed as an unclassified incident, so it never vanishes from the dispatcher's view.
11. **Free-tier budget guard:** the `GEMINI_DAILY_REQUEST_BUDGET` and `GEMINI_RPM` limits are enforced with database counts.
12. **LangSmith tracing** when `LANGSMITH_TRACING=true`. Traces are tagged with `report_id`, `prompt_version`, `model` and `mode`. Replay mode doesn't trace.

### Nice to have
- A CLI command `python -m app.extraction.rerun --prompt-version v2 --source eval` that re-extracts the eval reports under a new prompt or model, for comparison.
- A small `extraction_stats` section in `/health` showing model calls today, cache hit rate and fallback count.

### Out of scope
- Working out a location from text (Feature 13). The worker only stores `location_hint`.
- Transcribing voice notes (Feature 12). When a transcript exists, it is included in the prompt.
- Merge logic (Feature 5) and priority logic (Feature 6). This feature defines the hand-off and ships simple placeholder versions of both.
- Fine-tuning or training any model.

---

## Data Model

Uses the Feature 1 schema, with **two additions (flagged; they need the foundation migration or a follow-up migration):**

| Table | Column | Type | Notes |
|---|---|---|---|
| `reports` | `content_hash` | TEXT NOT NULL | `sha256(normalized_text \|\| photo_sha256 \|\| audio_sha256)`. Calculated at intake (Feature 2 owns writing it) and never changed. Index: `idx_reports_content_hash` WHERE `deleted_at IS NULL`. |
| `report_extractions` | `source_extraction_id` | UUID | Set when this row was copied from a cached extraction instead of produced by a model call. |

Rows written to `report_extractions` follow the contract:
- `hazards` holds the hazards object and `raw_output` holds the full `ExtractionOutput` plus the model's raw text.
- `model` is the model that actually answered: `gemini-2.5-flash`, `ollama/<vision model>`, or a cached row's original model.
- A failed attempt writes a row with `status = failed`, an `error` message and `latency_ms`, so the cost of every attempt is visible.

---

## Graph

```
load_report → check_cache ──hit──→ copy_cached ──────────────────────→ persist_and_place
                   │miss
                   ▼
            build_prompt → call_model → validate ──invalid (1st)──→ repair → validate
                                           │ valid                              │ invalid (2nd) → fail_attempt
                                           ▼
                                         embed → persist_and_place
```

| Node | What it does |
|---|---|
| `load_report` | Loads the report and its photo bytes, plus a transcript if one exists. Exits early, with nothing to do, if the report is soft-deleted or already has an active `incident_reports` link **and** a succeeded extraction for the current `PROMPT_VERSION`. |
| `check_cache` | Looks for a succeeded extraction for the current `PROMPT_VERSION` and `EMBEDDING_PROVIDER`: first for this `report_id`, then for any report with the same `content_hash`. |
| `copy_cached` | When the cached row belongs to another report, inserts a new row for this report with `source_extraction_id` set and the original `model`, output and embedding copied. When it belongs to this report, the existing row is reused. |
| `build_prompt` | Sends the prompt file, the report text and transcript, the photo, and the list of allowed enum values. Gemini receives the JSON schema of `ExtractionOutput` as a structured-output setting; Ollama receives it with its `format` option. |
| `call_model` | Calls Gemini or Ollama according to *Model calls and fallback*. |
| `validate` / `repair` | Pydantic validation. `repair` sends the validation errors back for one corrected answer. |
| `embed` | Embeds `summary + "\n" + report text + transcript` using the deployment's embedding provider. |
| `persist_and_place` | One database transaction: insert the extraction, then call `IncidentPipeline.place_report`, then commit. After the commit, `queue.complete(job)`. |
| `fail_attempt` | Inserts a failed extraction row. If this was the last attempt (`attempts == max_attempts`), runs the final-failure placement first. Then `queue.fail(job, error)`. |

The **mode** (`EXTRACTION_MODE` = `live` | `replay`) is read at startup. In `replay`, a cache miss goes straight to `fail_attempt` with the error `REPLAY_CACHE_MISS` and never calls a model.

## Model calls and fallback

- **Main model:** Gemini (`GEMINI_MODEL`, default `gemini-3.5-flash-lite`; `gemini-2.5-flash` is closed to new API keys), with a timeout of `MODEL_TIMEOUT_S` (default 30).
- **Fallback to Ollama** (`OLLAMA_VISION_MODEL`, default `llama3.2-vision`) for that call when Gemini:
  - returns HTTP 429 or `RESOURCE_EXHAUSTED`,
  - returns HTTP 500, 502, 503 or 504,
  - times out,
  - or the budget guard says the daily or per-minute limit is reached.
- **No fallback** on HTTP 400-type request errors (other than 429) or on safety blocks. Those are recorded as a failed attempt, because they would most likely fail on Ollama too, or indicate a bug.
- **If Ollama is unreachable** (`OLLAMA_URL` isn't set, or the connection fails), the attempt fails with `NO_MODEL_AVAILABLE` and the queue retries with backoff.
- **Budget guard:** before each Gemini call, the worker counts the `report_extractions` rows where `model LIKE 'gemini%'` and `source_extraction_id IS NULL`:
  - since the start of today (UTC), compared with `GEMINI_DAILY_REQUEST_BUDGET` (default 200);
  - in the last 60 s, compared with `GEMINI_RPM` (default 8).

  Defaults sit deliberately below the real free-tier limits, which change over time. Counting in the database works across several worker processes.
- **Embeddings:** `EMBEDDING_PROVIDER` is `gemini` (`gemini-embedding-001`, `output_dimensionality=768`) or `ollama` (`nomic-embed-text`). Embedding calls don't fall back to the other provider, because embeddings from different models can't be compared. An embedding failure counts as a failed attempt and is retried.

## Cache and replay

- **The cache key** is (`content_hash`, `PROMPT_VERSION`, `EMBEDDING_PROVIDER`). The cache is simply the `report_extractions` table; no extra storage.
- **Live mode** uses the cache as well. An identical resubmission (for example the same photo and text from a simulator fixture) costs no model call.
- **Replay mode never calls a model.** Feature 9 creates the cache by running the fixture reports once in live mode, or by importing a saved export of `report_extractions`.
- Copied rows keep the **original** `model`, so damage type accuracy can still be reported per model.

## Hand-off

```python
class IncidentPipeline(Protocol):
    def place_report(self, session, report_id: UUID, extraction_id: UUID | None) -> PlacementResult: ...
    # extraction_id None ⇒ unclassified placement after final failure

@dataclass
class PlacementResult:
    incident_id: UUID
    event_kind: EventKind          # create | merge
    already_placed: bool           # True when the report already had an active link (idempotent no-op)
```

- `DefaultIncidentPipeline` calls `MergeManager.place(...)` and then `PriorityManager.recalculate(session, affected_incident_ids)`, all inside the caller's transaction.
- **This feature ships placeholder versions of both:**
  - `StandaloneMergeManager` always writes a `create` event, a new incident and an `incident_reports` link, and fills in the cached fields (centroid = report location, radius = `max(location_accuracy_m, 10)`, damage type, `report_count = 1`).
  - `NoopPriorityManager` sets `priority = 0` and `priority_reasons = []`.
- Features 5 and 6 replace them through dependency injection. The worker itself doesn't change.
- **Idempotency:**
  - `place_report` first checks for an active `incident_reports` row for the report. If one exists, it returns `already_placed=True` and writes nothing.
  - Extraction rows are de-duplicated by the `check_cache` hit for this `report_id`.
  - So a crash between the commit and `queue.complete` is harmless: the expired lease leads to a re-run that does nothing.

---

## API Changes

None that the public can call. The internal interfaces are `IncidentPipeline`, `MergeManager.place` and `PriorityManager.recalculate` (above). The new settings go in `.env.example`:

`EXTRACTION_MODE`, `PROMPT_VERSION`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_DAILY_REQUEST_BUDGET`, `GEMINI_RPM`, `OLLAMA_URL`, `OLLAMA_VISION_MODEL`, `EMBEDDING_PROVIDER`, `MODEL_TIMEOUT_S`, `WORKER_CONCURRENCY`, `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`.

## UI Changes

None directly. Unclassified incidents (`damage_type IS NULL`) need a visible style on the map and list; Feature 4 owns that.

---

## Edge Cases

1. **Gemini returns 429 partway through a storm.** That call falls back to Ollama. If Ollama is also down, the attempt fails and is retried with backoff. Once the daily budget is used up, every call goes to Ollama without trying Gemini first.
2. **The model returns invalid JSON or a damage type outside the enum.** It gets one repair attempt. If that fails, the attempt fails. After `max_attempts`, the report is placed as unclassified.
3. **The photo isn't damage at all** (a selfie, a pet). The model still has to choose a type, but returns low `confidence`. The merge engine (Feature 5) doesn't auto-merge reports below `MERGE_MIN_CONFIDENCE`, and priority (Feature 6) shows a 0-point `LOW_CONFIDENCE` reason.
4. **Reported damage outside the four types** (for example a house fire). This is handled as in case 3. If `people_in_danger` is true, the 911 notice is shown. The ranking is never changed by it.
5. **The worker crashes after committing but before `queue.complete`.** The lease expires and the job runs again. `load_report` exits early and `place_report` returns `already_placed`. Nothing is duplicated.
6. **The worker crashes after the model call but before committing.** Nothing was saved, so the re-run calls the model again. The cost is one extra call, which is acceptable.
7. **Two workers get the same report.** The queue's `SKIP LOCKED` prevents this. Even if it happened (a late worker after its lease expired), the unique active `incident_reports` index makes a second placement fail, and the transaction rolls back.
8. **Replay with a missing cache entry.** The job fails with `REPLAY_CACHE_MISS` and is never sent to a model. Feature 9's replay report counts these, so the cache can be completed.
9. **Embedding provider changed between runs.** The cache key includes the provider, so old rows aren't reused and the merge engine only compares embeddings from the same model.
10. **The report has no photo, only text, or text in another language.** The prompt handles text-only reports. Prompt v1 is English only; other languages may get low confidence (see *Open questions*).
11. **A very large or corrupt photo.** Intake (Feature 2) checks photos. If loading still fails here, the attempt fails with `PHOTO_UNREADABLE`, and the final failure places the report as unclassified.
12. **LangSmith is down or over its trace limit.** Tracing errors are logged and ignored. They never fail a job.

---

## Testing Criteria

### Happy path
- With a fake model client: claim → extract → validate → embed → one transaction writes the extraction, a `create` event, the incident and its link → the job is `done`.
- The extraction row has `prompt_version`, `model`, `embedding_model`, `latency_ms` and a 768-dimension embedding.
- A second identical report (same `content_hash`) creates a copied row with `source_extraction_id` set, and the fake client is called 0 times.
- Replay mode over 50 fixture reports with a fully filled cache makes 0 model calls, and all 50 jobs are `done`.

### Edge cases
- The fake Gemini returns 429, a 5xx error, or times out → Ollama is called, and `model` records the Ollama model.
- The budget is used up (seeded extraction rows) → Gemini is never called.
- A 400-type error → no fallback, and a failed row is written.
- Invalid output, then a valid repair → succeeds. Invalid twice → a failed row is written and the job is retried.
- Last attempt fails → an unclassified incident exists (`damage_type IS NULL`) and the job is `failed`.
- A crash is simulated between commit and complete, then the job runs again → still exactly one extraction and one active link.
- Replay with a cache miss → `REPLAY_CACHE_MISS`, and 0 model calls.
- The output schema rejects a damage type outside the enum, a confidence outside 0–1, and an unknown `water_depth`.

### Real-model smoke test (manual, not run in CI)
- 5 labeled photos through Gemini and 5 through Ollama, with the results saved for Feature 9 to compare.

---

## Dependencies

- Feature 1: schema, `Queue` and settings.
- Feature 2: reports are added to the queue under topic `extract_report` with `dedupe_key = report_id`, and Feature 2 **writes `content_hash`**.
- A Gemini API key from AI Studio (free tier). Ollama installed locally with the vision and embedding models pulled.
- Features 5 and 6 replace the placeholder managers. Feature 9 creates the replay cache.

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (0 model calls in replay, nothing lost or processed twice, under 10 s median)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] Data model changes listed and flagged; new columns follow the column-type rules
- [x] Soft delete: never-changed tables follow the Feature 1 exceptions
- [x] No public API; internal interfaces and settings defined
- [x] 12 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed

---

## Decisions made without asking

- **Cache key is the content hash, not the report ID.** Alternative: key by `report_id`. Why: replayed storms create new report IDs, so a report-ID key would never hit.
- **New `reports.content_hash` and `report_extractions.source_extraction_id` columns.** Alternative: a separate cache file. Why: the database already holds every output, and copied rows keep the audit trail.
- **Fallback is per call, on 429, 5xx, timeouts or the budget guard.** Alternative: fall back on any error. Why: 400-type and safety errors are bugs or content problems that Ollama wouldn't fix.
- **No embedding fallback.** Alternative: fall back to Ollama embeddings. Why: mixing embedding models breaks merge similarity.
- **Budget counted from the database with conservative defaults (200 a day, 8 a minute).** Alternative: an in-memory counter. Why: it works across processes and survives restarts.
- **One repair attempt.** Alternative: none, or several. Why: it fixes most formatting slips for the cost of at most one extra call.
- **Unclassified placement on the final failure.** Alternative: leave the report out of every incident. Why: no report should disappear from the dispatcher's view.
- **Extraction and placement in one transaction; queue completion after the commit.** Alternative: also complete the job in the same transaction. Why: the `Queue` interface has no session parameter (it has to work for Kafka too), and idempotent placement already covers the crash window.
- **Embedding text is the summary plus the report text plus the transcript.** Alternative: embed the image. Why: the vision model's summary describes the image, and text embeddings are cheap and work with both providers.
- **No tracing in replay mode.** Alternative: trace everything. Why: protects the LangSmith free-plan trace limit.

## Open questions for the user

- Should prompt v1 handle non-English reports, or is English only fine for the prototype?
- Is `llama3.2-vision` acceptable as the local fallback? It needs roughly 8 GB of RAM. `moondream` is lighter but less accurate.

---

## Reconciliation (2026-12-22)

See `_shared-contracts.md` → *Cross-spec resolutions*. Where this spec says otherwise, these win:

- **R5:** in replay mode, when no `report_extractions` row has the same `content_hash`, look in the `evals/cache/*.jsonl` files (`REPLAY_CACHE_DIR`) before failing with `REPLAY_CACHE_MISS`.
- **R7:** when the budget guard postpones jobs, report `extraction_paused` and its reason through `queue.stats`.

---

## Open questions resolved (2026-12-22)

The user accepted the defaults. See `_shared-contracts.md` → *User decisions*.

- D3: `llama3.2-vision` is accepted as the fallback.
- D6: prompt v1 is English only.
- D7: `people_in_danger` adds no priority points.
