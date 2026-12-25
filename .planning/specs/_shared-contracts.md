# Shared contracts: disaster-damage-triage

**Created**: 2026-12-22. Every feature spec must follow these. If a spec needs to change one, flag it in that spec's "Decisions made without asking" section instead of quietly using something different.

## API conventions (FastAPI)
- Prefix `/api/v1`. JSON uses snake_case. Timestamps are ISO 8601 UTC with a `Z` suffix.
- RPC style:
  - Reads use `GET` with **query parameters, never path parameters**, for example `GET /api/v1/incident?id=...`.
  - Lists use `POST .../list` with a body containing `offset` (default 0) and `limit` (default 50, maximum 200), plus filters and sort.
  - Every change uses `POST`, for example `POST /api/v1/incident/split`. `PUT`, `PATCH` and `DELETE` are never used.
  - List responses: `{ "items": [...], "total": n, "offset": n, "limit": n, "has_more": bool }`.
- Errors: `{ "error": { "code": "SNAKE_CASE_CODE", "message": "human readable", "status": 400, "details": [{"field": "...", "message": "..."}] } }`
- Request validation failures return **422** with code `VALIDATION_ERROR` (FastAPI's default); 400 is for well-formed requests the business rules reject.
- Layers: routers stay thin and call services or managers; database access lives in repository modules. Routers never touch the database directly.

## Auth
- **Resident side** (`/api/v1/reports`, `POST`): no login. Rate-limited per IP (setting `INTAKE_RATE_LIMIT_PER_MIN`, default 10).
- **Dispatcher side:** one shared password (`DISPATCHER_PASSWORD`). `POST /api/v1/auth/login` sets a signed, HTTP-only session cookie. Every dispatcher endpoint requires it. No user accounts.

## Domain enums (Python `StrEnum`, mirrored by database `CHECK`s)
- `DamageType`: `fallen_tree`, `flooding`, `road_damage`, `downed_line`
- `Severity`: `low`, `medium`, `high`
- `IncidentStatus`: `open`, `merged`, `closed`
- `EventKind`: `create`, `merge`, `split`, `undo` (plus `status_change` and `work_order_*` if a spec adds them; any addition must be flagged)
- `LocationSource`: `gps`, `exif`, `manual`, `landmark`, `none`. **This adds `exif` to the foundation spec; Feature 2 owns that change.**

## Extraction output (Feature 3 produces it; Features 5, 6, 8 and 9 use it)
```json
{
  "damage_type": "fallen_tree",
  "severity": "high",
  "hazards": {
    "road_blocked": true,
    "live_wire": false,
    "structure_hit": false,
    "vehicle_involved": false,
    "water_depth": "none"
  },
  "summary": "Large oak across both lanes of Maple St near the school.",
  "location_hint": "near the school on Maple",
  "people_in_danger": false,
  "confidence": 0.86
}
```
- `water_depth` is one of `none`, `shallow` or `deep`.
- `location_hint` is free text taken from the report. Feature 13 uses it.
- **`people_in_danger: true` never changes the ranking.** The intake confirmation and the incident detail show "This may be an emergency — call 911." This prototype is not an emergency system.
- Stored in `report_extractions`: `hazards` holds the hazards object; `raw_output` holds the full object.

## Priority output (Feature 6 produces it)
- `incidents.priority` is an integer from 0 to 100.
- `incidents.priority_reasons` is `[{ "code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 30 }]`, sorted by points, highest first.
- The rule weights are config data (a YAML file), not code.

## Live updates (Feature 4 owns it)
- `GET /api/v1/stream` is a server-sent events (SSE) stream for the dispatcher.
- The API process follows `incident_events` (and `queue_jobs` counts) using a cursor on (`created_at`, `id`). Following the database rather than in-process memory is what lets the separate worker process trigger updates.
- Event names: `incident.updated` (payload: `incident_id`), `queue.stats`. Clients then fetch the incident again.

## Merge settings (Feature 5 owns them; Feature 9 tunes them)
`MERGE_MAX_DISTANCE_M` (default 150), `MERGE_TIME_WINDOW_H` (default 12), `MERGE_MIN_SIMILARITY` (default 0.75). A match also requires the same `damage_type`.

## Town
- One town is set in configuration: `TOWN_NAME`, `TOWN_BBOX` (min_lon, min_lat, max_lon, max_lat) and `TOWN_CENTER`.
- **Which town is still undecided (open question for the user).** Specs refer to the settings, not a specific place.
- Reports outside `TOWN_BBOX` are rejected at intake.

## Frontend
- One React app. Resident route `/report`; dispatcher routes `/dispatch` (map and list), `/dispatch/incident?id=` and `/dispatch/work-order?id=`.
- A single API client module that converts keys between camelCase (TypeScript) and snake_case (JSON). It extracts `error.message` for display. It uses optional chaining with safe defaults when reading responses.
- Every screen has designs for its loading, empty, error and success states. It must work at a 375 px width.

---

## Cross-spec resolutions (2026-12-22, binding: these override individual spec text where they differ)

### R1. Locking order for anything that changes incident membership
Placement, split and undo are all `MergeManager` methods (Feature 5). Each, in one transaction:
1. takes `pg_advisory_xact_lock(hashtext('merge:' || damage_type))` (Feature 5's lock for that damage type);
2. locks every affected `incidents` row with `SELECT … FOR UPDATE`, in ascending ID order (Feature 7's rule);
3. checks `expected_version` when a dispatcher made the request;
4. writes its changes and increments `incidents.version`.

Actions that don't change membership (close, reopen, work order changes) take only step 2. Because the type lock is always taken before any row lock, there can be no deadlock.

Feature 7's endpoints only check the request and call `MergeManager.split` or `MergeManager.undo` with `expected_version`; the logic described in Feature 7 is implemented inside those methods.

### R2. Merge blocks are never removed in v1
Feature 7's "button to remove a block" is **cut from v1**. The page lists the blocks but can't remove them. This matches Feature 5 (blocks never removed) and the decision that undoing an undo isn't supported. Revisit it together with undo-of-undo.

### R3. `reports.received_at` makes the merge time window testable
- New column `reports.received_at TIMESTAMPTZ NOT NULL`. For resident reports it equals `created_at`.
- Requests carrying a valid `SIMULATOR_TOKEN` (source `simulator` or `eval`) may send `simulated_received_at`, which is used instead.
- **All logic that depends on time** (the merge time window, priority tie-breaks, ordering) uses `received_at`. `created_at` stays a technical audit column.
- This removes the "time window can't be tested" limitation in Feature 9 and lets the storm replay use realistic timing.

### R4. One effective location, as a database view
- `effective_location` is the **database view `report_effective_locations`** (`report_id`, `location`, `accuracy_m`, `source`), not a function you call once per report, so the PostGIS merge queries stay set-based.
- Feature 1 creates the view as `reports.location` (with `accuracy_m` = `location_accuracy_m`).
- Feature 13 replaces the view definition to add geocodes.
- Features 4, 5, 6, 7 and 9 read locations **only** through this view.

### R5. Replay cache: one design
- **Setting name:** `EXTRACTION_MODE` = `live` | `replay`. Feature 9's `EXTRACTOR=` means the same setting.
- **Cache key:** (`content_hash`, `PROMPT_VERSION`, `EMBEDDING_PROVIDER`). `content_hash` is SHA-256 of the normalized text plus the SHA-256 of the photo bytes **as the server received them** (the phone-shrunk upload, before the server re-encodes it) plus the SHA-256 of the audio bytes. **Feature 2 calculates and writes it at intake** with `app/domain/content_hash.py` (R12), and Feature 9's loader must call the same function on the same bytes.
- **Lookup order:**
  1. `report_extractions` rows for the same `content_hash` (Feature 3);
  2. if there are none, the committed files `evals/cache/extractions-<model>-<prompt_version>.jsonl` (Feature 9), written into a new `report_extractions` row with `source_extraction_id` null and the recorded `model`.
- **A miss in replay mode** fails the job with `REPLAY_CACHE_MISS` and never calls a model.
- **The JSONL files** are the portable form used in CI and on fresh databases. `evals record` is the only command that writes them.

### R6. Intake owns the simulator token
Feature 2 accepts the `X-Simulator-Token` header (setting `SIMULATOR_TOKEN`). When it's valid, the request:
- skips the rate limit;
- may set `source` to `simulator` or `eval`;
- may send `simulated_received_at` (see R3).

Without the token, `source` is always `resident`.

### R7. The map shows an "extraction paused" banner
When the Gemini budget guard is postponing jobs (Feature 3, Feature 11), `queue.stats` in the SSE stream includes `extraction_paused: true`, a `reason`, and optionally `resumes_at` (ISO 8601 UTC, when the guard expects to resume), and `/dispatch` shows a banner. Owner: Feature 4.

### R8. Schema changes moved into Feature 1
To avoid migrations on tables that never change, these columns are part of Feature 1's first migration:
- `reports`: `content_hash`, `photo_taken_at`, `received_at`; `exif` added to `location_source`.
- `report_extractions`: `source_extraction_id`.
- `incidents`: `version`, `closed_reason`.
- `incident_events.kind`: adds `status_change`, `work_order_drafted`, `work_order_approved`, `work_order_rejected`.
- The `report_effective_locations` view.

These stay with their own features:
- `work_orders` (Feature 8)
- `report_transcripts` and the `transcribe_report` topic (Feature 12)
- `report_geocodes` and `pg_trgm` (Feature 13)
- `queue_jobs.published_at` (Feature 10)

### R9. Naming
- `PhotoStore` is renamed **`MediaStore`** (Feature 2), because it also stores audio for Feature 12.
- `GET /api/v1/config` (Feature 2) returns the public settings the frontend needs: town name, bounding box and centre, whether voice is enabled, and `passcode_required` (see R11).

### R10. Design system (2026-12-22)
Every screen uses the civic-utility tokens in `.planning/design/system/tokens.md` (colors, Public Sans, spacing, sizing, Lucide icons). No Tailwind, no emoji in the UI. Every resident view carries the footer "Portfolio prototype · not operated by {TOWN_NAME} · reports are not monitored".

### R11. Intake passcode API (Feature 2 owns it; from the report-intake Design Gate)
- `GET /api/v1/config` includes `passcode_required: bool` (true when `INTAKE_PASSCODE` is set).
- The resident's code travels in the `X-Intake-Passcode` header on `POST /api/v1/reports` and on `GET /api/v1/intake/check`.
- `GET /api/v1/intake/check` returns `204` for a good code and `401 PASSCODE_INVALID` otherwise. It is rate-limited like intake.
- `POST /api/v1/reports` with a missing or wrong code returns `401 PASSCODE_INVALID` before any photo is read. The client keeps the report in IndexedDB and asks for the code again.
- Comparison uses `hmac.compare_digest`. The simulator token (R6) skips the passcode.

### R12. Cross-plan agreements (2026-12-22, from the Feature 2–4 plans)
- **Extraction job:** topic `extract_report`, `dedupe_key = str(report_id)`, payload exactly `{"report_id": "<uuid>"}`. Photos are read with `MediaStore.get(key)` (raises `MediaNotFound`); the worker mounts the same media volume as the API.
- **Content hash:** one function, `app/domain/content_hash.py` (Feature 2). Feature 3's replay cache and Feature 9's loader import it; nothing re-implements it.
- **`raw_output`** on `report_extractions` is exactly the extraction output object, so `raw_output->>'people_in_danger'` and `->>'summary'` work at the top level.
- **Priority before Feature 6 is NULL** with `priority_reasons = []`, never 0. NULL means "Not ranked yet".
- **Extraction pause** lives in the database: table `system_flags`, key `extraction_pause` (Feature 3, migration 0006), read through `ExtractionPauseRepository(session).current()`. It's set only when jobs are actually postponed (budget exhausted and no fallback model reachable), it expires on its own at `resumes_at`, and `reason` is a code (`daily_budget` | `rate_limit`) that the client maps to copy.
- **Migrations:** Feature 2 adds none; Feature 3 owns 0005 and 0006; Feature 4 owns 0007.
- **Rate limiting:** one `RateLimiter` in `backend/app/rate_limit.py` (Feature 2), shared by intake, status polling (its own bucket), the passcode check and dispatcher login.

---

## User decisions (2026-12-22, defaults accepted, binding)

- **D1. Town:** **Pleasanton, California** (the user's own town, so they can take test photos there). Defaults:
  - `TOWN_NAME=Pleasanton`
  - `TOWN_CENTER=-121.8747,37.6624` (lon, lat; downtown, Main Street)
  - `TOWN_BBOX=-121.95,37.61,-121.80,37.71` (min_lon, min_lat, max_lon, max_lat). This is a rough rectangle around the city; check it against the OpenStreetMap city boundary before the hosted demo, and before Feature 13 downloads the town's map data.
  - The UI never implies the City of Pleasanton runs this (contracts R10 footer).
- **D2. Labeled dataset:** about 100 reports, mostly the user's own photos, with openly licensed photos only to fill gaps (each listed in `LICENSES.md`).
- **D3. Local fallback model:** `llama3.2-vision` (about 8 GB of RAM) is accepted.
- **D4. Approving a work order doesn't close the incident.** The dispatcher closes it separately.
- **D5. Hosted demo:**
  - `/report` needs a passcode (setting `INTAKE_PASSCODE`, with no passcode needed locally when it's unset);
  - voice notes are off;
  - a GitHub Actions job keeps Supabase awake every 3 days;
  - the dispatcher has a "Replay storm" button that uses cached extractions only.
- **D6. Deferred to after v1:** undoing an undo, removing merge blocks, moving a report to another incident, and non-English reports (prompt v1 is English only).
- **D7. Starting values accepted:** merge within 150 m, 12 h and 0.75 similarity; the priority weights in the YAML file; the landmark targets; a 30 s Whisper target. All are tuned against the evals and never claimed as results. `people_in_danger` adds **no** priority points; it only triggers the 911 notice.
- **D8. Crew and equipment categories** in work orders use the Feature 8 spec's list as written. They're demo values, not real public works categories.
- **D9. Low-confidence extractions are placed as unclassified (2026-12-23).** The model must pick one of the four damage types, so a photo with no damage (the first live test: deer by a fence) came back as `fallen_tree` with confidence 0.1. When a succeeded extraction's `confidence` is below `EXTRACTION_MIN_CONFIDENCE` (default 0.4, tuned by Feature 9's evals), the report is placed exactly like a failed extraction: an unclassified incident with `damage_type` NULL. The extraction row is still stored unchanged, so the decision can be re-run with another threshold. The schema and the four damage types stay as they are. Feature 3 owns this; Feature 5 must not merge on a low-confidence extraction's type, and Feature 9 reports how many reports fall below the threshold.
- **D10. Week 2 is merging and ranking first (2026-12-23).** See `plans/week-2.md`. From 0006 on, migrations are numbered in build order, superseding R12's fixed 0006/0007: 0006 is `system_flags`, and Feature 4's events index takes the next free number when week 3 builds it.
- **R13. Features 5 and 6 reconciled (2026-12-23).** One confidence setting, `EXTRACTION_MIN_CONFIDENCE`; `MERGE_MIN_CONFIDENCE` is dropped. Low-confidence extractions are passed to `place` by ID, never merged by type, and add only the report count and `people_in_danger` to ranking. The merge manager is the only caller of `recalculate` during placement, merge, split and undo. The current extraction is newest `created_at`, then `id` DESC, everywhere. Undo with nothing left fails with `NOTHING_TO_UNDO`; an emptying split is `SPLIT_WOULD_EMPTY_INCIDENT`; `incidents.version` starts at 1. Feature 7's spec adopts these in week 3.
- **D11. Single-report incidents (2026-12-24).** An incident with exactly one active report gets a 0-point informational reason, `SINGLE_REPORT` ("Based on 1 report"), so the dispatcher can see the priority rests on one report. Scores are unchanged. Whether to cap what one report can earn is decided by Feature 9's evals against the top-10 target, not now.
- **D12. Week 3 is measurement first (2026-12-24).** See `plans/week-3.md`: the stream, held updates and heartbeat, then Feature 9's evals and 500-report replay. Features 7 and 8 move to week 4. Cut: Feature 10 (Kafka), Feature 12 (voice notes), Feature 13 (landmark location), the Ollama fallback and LangSmith tracing.
- **R14. Feature 9 reconciled (2026-12-24).** The storm's "0 duplicates" check counts placement events per report by `evidence.report_id`, because an absorption merge legitimately writes a second merge event that names the report. `REPLAY_CACHE_MISS` ends a job at once. The dataset may label 3–5 reports `damage_type: null` (no damage); they count as correct only when unclassified. Urgent-in-top-10 is reported per split and on `all`. Commands run as `python -m app.evals` / `app.storm`. The hosted replay button and reset belong to Feature 11.
- **D13. Week 4 finishes the story, then ships (2026-12-24).** See `plans/week-4.md`: Features 7 and 8, then Feature 11. The rest of Features 2–4 is cut; they are done at their current scope.
- **D14. The hosted demo is cut from week 4 (2026-12-24).** Week 4 builds Features 7 and 8 and, from Feature 11, only CI, the README and the demo script (about 33–35 hours). Hardening, Render and Supabase, and the replay buttons are deferred with `plans/ship.md` kept as written. Small cuts inside Features 7 and 8 are listed at the top of their plans.
