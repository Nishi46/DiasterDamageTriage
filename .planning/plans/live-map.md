# Plan: live-map

> **Reconciled by the lead (2026-12-22), binding over the text below:**
> - **Placeholder priority is NULL** (with empty reasons) until Feature 6. Spec issue 9, the Feature 6 dependency row and the "What I need from Feature 3" note are decided that way.
> - **Migration:** this feature's index migration is **0007** with `down_revision = "0006"` (Feature 3 owns 0005 and 0006; Feature 2 adds none). `system_flags` arrives in Feature 3's **0006**.
> - **Rate limiting:** reuse Feature 2's `RateLimiter` in `backend/app/rate_limit.py` (`hit(bucket, key) -> RateDecision`). Task 3 is dropped; the login limit is a new bucket.
> - **No dialog, popover, menu or segmented-control primitives come from Feature 2;** this feature builds them under `src/components/`.


**Spec**: .planning/specs/live-map.md
**Design**: .planning/design/screens/live-map.md (approved; wins on copy, states and behaviour)
**Epic**: disaster-damage-triage (Feature 4)
**Created**: 2026-12-22
**Status**: draft
**Mode**: full-stack (backend API and stream, plus the whole `/dispatch` UI)

Binding order when sources disagree: `_shared-contracts.md` cross-spec resolutions and user decisions (R7 paused banner with `resumes_at`, R10 design system, D1 Pleasanton, D5 replay slot, D7 `people_in_danger` adds no points) → the approved design → the spec's *Design Gate alignment*, *Open questions resolved* and *Reconciliation* sections → the rest of the spec. Where this plan departs from the spec, it says so under *Decisions made without asking* or *Spec issues found*.

**Planned against the code as it is** (Feature 1 built): sync SQLAlchemy 2 with psycopg 3; `Settings` in `app/config.py`; the error shape and `ApiError` in `app/api/errors.py`; FastAPI wiring in `app/api/deps.py`; `PostgresQueue.stats()` returning all four statuses; migrations 0001–0004 hand-written; `incidents.version` **already exists** (default 1); `incident_events` has only `(incident_id, created_at)` indexed; `tests/conftest.py` gives a real, truncated Postgres per test; the frontend has `src/lib/api.ts` (`getJson`, `postJson`, `ApiError`), `src/lib/caseConvert.ts`, Vitest with jsdom and `maplibre-gl` installed.

---

## Depends on Feature 2 (report intake)

Feature 2 owns the shared frontend foundations. The first frontend task here (task 27) waits for all of them:

| From Feature 2 | Used here for |
|---|---|
| `react-router` with routes `/report` and `/dispatch/*` (a placeholder element is enough) | Task 37 replaces the `/dispatch/*` placeholder with a lazy-loaded route tree |
| `src/styles/tokens.css` (every token in `tokens.md` as a CSS custom property, including the priority, map, sizing and motion tokens) | Every CSS module here |
| `@fontsource/public-sans` (400/600/700) and `lucide-react` | Typography and every icon |
| Shared primitives: button variants (primary, secondary, text), the status line, the error summary, the footer | Login, list states, header buttons |
| `src/lib/api.ts` with `credentials: 'same-origin'`, case conversion and `error.message` extraction (already mostly there) | All API modules here |
| A `RateLimiter` helper, **if** Feature 2 builds one for intake first | Login rate limit (task 3 builds it otherwise; see *What I need from Feature 2*) |

Primitives Feature 2 won't build, planned here under `src/components/ui/`: `Popover`, `Menu`, `Sheet` (one component for the filters drawer and the bottom-sheet card), `SegmentedControl`. The listbox lives in `IncidentList` because its keyboard model is specific to the list.

## Depends on Features 3, 6, 7 and 9 (the screen works before each of them)

| Feature | What it gives | Until it exists |
|---|---|---|
| 3 (extraction) | Incidents (via `StandaloneMergeManager`), `report_extractions.raw_output` (`summary`, `people_in_danger`), the paused state | The list and map are empty; `seed` and task 59's load seeder fill them. Paused comes from `NeverPausedReader` (always false) until Feature 3's migration 0006 (`system_flags`) and `ExtractionPauseRepository` land; then `deps.py` switches to `RepositoryPauseReader`. |
| 6 (priority) | `priority`, `priority_reasons`, `max_score` | Incidents should show "Not ranked yet", but Feature 3's plan currently writes `priority = 0`, so until Feature 6 they show "0 · Low" unless that changes (see *Spec issues* 9). `max_score` defaults to 100 behind a `PriorityScale` protocol. |
| 7 (incident detail) | `GET /api/v1/incident?id=` following `merged_into_id`; the `/dispatch/incident` page | The preview card shows the fallback "This incident is no longer in this view." **Open incident** links to `/dispatch/incident?id=` regardless (a 404 page until Feature 7). Task 58 upgrades the card when Feature 7 lands. |
| 9 (replay) | Replay endpoints, dialog, chip | Empty `ReplayMenuSlot` and `ReplayChipSlot` components render nothing. |

---

## Architecture decisions made while planning

| Decision | Alternative | Why |
|---|---|---|
| **Signed cookie with `itsdangerous.URLSafeTimedSerializer`** (payload `display_name`, `issued_at`; `max_age` = `SESSION_TTL_H`) | Starlette `SessionMiddleware` | One small, testable module; no middleware touching every request (the resident side never needs a session). |
| **In-process sliding-window rate limiter** with an injected clock and a cap on tracked keys | A table in Postgres | One API process on Render; a restart resetting the window is acceptable for a demo. Reused by intake if it lands first. |
| **One `StreamHub` per API process: an asyncio poller task with DB reads in `anyio.to_thread`** and one bounded `asyncio.Queue` per subscriber | `sse-starlette`; a DB poll per connection; `LISTEN/NOTIFY` | Matches the sync DB stack, keeps DB load flat however many tabs are open (spec decision), no extra dependency. `StreamingResponse` with an async generator is enough. |
| **Poll with a short lookback** (`created_at > cursor − STREAM_LOOKBACK_S`) plus a bounded set of seen event IDs | The spec's strict `(created_at, id) > cursor` | `created_at` is the *transaction start* time, so a placement transaction that commits after a later one can be skipped forever by a strict cursor. Duplicates are harmless (clients refetch); a miss isn't. See *Spec issues* 2. |
| **Read model in one repository** (`IncidentReadRepository`) built on SQLAlchemy Core with CTEs and `LATERAL` joins | ORM relationships | Filters, counts, summary, `people_in_danger` and `location_source` are set-based and must agree; one `matching` CTE feeds list, counts and map. |
| **Locations only through the `report_effective_locations` view** for `location_source`; centroid and radius from the incident's cached columns | Reading `reports.location` | Contract R4. Feature 13 changes the view without touching this code. |
| **Priority bands defined on both sides** (`app/domain/incidents.py` and `src/lib/priority.ts`) with the same boundary table in both test files | Frontend only (the spec) | `/list` returns `priority_band` and `counts.high/medium/low`, which the backend must compute. See *Spec issues* 4. |
| **`priority_capped` from a `PriorityScale` protocol** (`max_score()`), default 100 | Reading `rules.yaml` here | Feature 6 owns the YAML; it swaps the provider in `deps.py`. |
| **Paused state read from Feature 3's `system_flags` row** (key `extraction_pause`) through its `ExtractionPauseRepository(session).current() -> ExtractionPause(paused, reason: ExtractionPauseReason | None, resumes_at)`, behind a one-method `ExtractionPauseReader` protocol, on each stats tick | Waiting for Feature 3; computing it here | The worker is another process, so the state has to come from the database. Feature 3 owns the row and its expiry (`current()` returns `paused=False` once `resumes_at` has passed, so a dead worker can't leave the banner stuck). The protocol lets this feature build and test before migration 0006 exists (default `NeverPausedReader`). |
| **Pin numbers drawn into the pin images** (generated on demand from MapLibre's `styleimagemissing`, ids like `pin-high-82`, `cluster-12-medium`) | A symbol layer `text-field` | Text needs glyphs from the tile host. When OpenFreeMap is down the pins must still show their numbers (edge case 11); images have no outside dependency. At most ~410 images. |
| **Style loaded by our own fetch with a 5 s timeout, falling back to a local background-only style** | `new Map({ style: url })` | If the style JSON itself fails, MapLibre never fires `load` and our layers never appear. The fallback keeps pins on `--color-surface-sunken`. |
| **MapLibre behind a `MapView` adapter** (`mapView.ts` interface, `maplibreMapView.ts` implementation) | Using MapLibre directly in components | jsdom has no WebGL; components are tested against a fake adapter, and the real one is checked manually. |
| **Uncertainty circles from a 15-line `circlePolygon()`** | `@turf/circle` | One fewer dependency; trivially testable. |
| **Refresh is a throttle with a trailing flush** (`REFRESH_INTERVAL_MS = 1000`) | A true debounce (the spec's word) | A debounce never fires while events keep coming, which would break the 3 s goal during a storm. See *Spec issues* 6. |
| **TanStack Query `useInfiniteQuery` for the list** (pages of 50, deduped by `id` when flattened) and `useQuery` for the map, both with `placeholderData: keepPreviousData` | Growing `limit` | The contract caps `limit` at 200; "Show 50 more" must page past it. |
| **The `/dispatch/*` tree is lazy-loaded** (`React.lazy`) | One bundle | MapLibre is about 800 KB; residents on weak phone signal must not download it. |
| **Held-list logic as pure functions** (`shouldHoldList`, `computeAnchoredScrollTop`, `diffForTags`) with thin hooks around them | Logic inside components | The spec requires these as pure, unit-tested functions. |
| **Filters live in the URL query string**, parsed by one module | Component state | Needed for "return with the same filters" after session expiry (edge case 4), not just a nice-to-have. |

---

## Components

### Backend

| Component | Type | Purpose |
|---|---|---|
| New `Settings` fields | Config | Auth, stream, map and serving settings (task 1). |
| `session_token` | Security (pure) | Sign and verify the session payload with expiry. |
| `SlidingWindowLimiter` | Security (pure) | Per-IP login limit. |
| `AuthManager` | Manager | Constant-time password check, display name rules, issue and read sessions. |
| `require_dispatcher` | FastAPI dependency | Reads the cookie, returns `DispatcherSession`, or raises 401 `UNAUTHENTICATED`. |
| `auth` router | Router | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`. |
| Migration 0007 | Data | `idx_incident_events_created_at_id`. |
| Incident read domain | Domain | `IncidentFilter`, `IncidentSort`, `PriorityBand`, `priority_band()`, `IncidentListItem`, `IncidentCounts`, `IncidentMapPoint`, `PriorityScale`. |
| `IncidentReadRepository` | Repository | `list`, `counts`, `map` from one shared `matching` CTE. |
| `IncidentQueryManager` | Manager | Builds list and map results, bands, `priority_capped`. |
| `incidents` router | Router | `POST /incidents/list`, `POST /incidents/map`. |
| `IncidentEventRepository` | Repository | Events after a cursor, with lookback. |
| `QueueStatusManager` | Manager | Queue counts plus paused fields; failed jobs list. |
| `ExtractionPauseReader`, `NeverPausedReader`, `RepositoryPauseReader` | Protocol, default and adapter | Paused state; the adapter wraps Feature 3's `ExtractionPauseRepository`. |
| `QueueJobRepository` | Repository | Failed jobs, newest first. |
| `sse` | Pure | Formats SSE frames. |
| `StreamHub` | Stream infrastructure | Shared poller, subscribers, buffers, stats and heartbeats. |
| `stream` router | Router | `GET /stream`. |
| `queue` router | Router | `POST /queue/failed/list`. |
| `mount_frontend` | Web | Serves `frontend/dist` with an SPA fallback, never shadowing `/api` or `/media`. |
| `seed_load` script | Dev tool | Inserts N incidents for the 2000-pin performance check. |

### Frontend

| Component | Purpose |
|---|---|
| `types/incident.ts` | Types from the spec (with `unclassified` and `includeUnranked`). |
| `lib/priority.ts` | `priorityBand`, band labels, icons, CSS class names. |
| `lib/filterParams.ts` | URL ↔ `IncidentFilter`. |
| `lib/refreshScheduler.ts` | Throttle with trailing flush. |
| `lib/listHold.ts` | `shouldHoldList`, `computeAnchoredScrollTop`. |
| `lib/listChanges.ts` | Meaningful-change diff, words for tags, collapse above 5. |
| `api/auth.ts`, `api/incidents.ts`, `api/queue.ts`, `api/stream.ts` | API calls and the `EventSource` wrapper. |
| `hooks/useSession.ts`, `hooks/useIncidentData.ts`, `hooks/useIncidentStream.ts`, `hooks/useHeldList.ts`, `hooks/useAnnouncer.ts` | State glue. |
| `routes/dispatch/LoginPage`, `RequireSession`, `DispatchRoutes`, `DispatchPage` | Routes and layout. |
| `components/incidents/*` | Badge, type label, flag, location text, row, listbox, list panel, pill, filters, summary line, preview card. |
| `components/map/*` | `MapView` adapter, MapLibre implementation, pin images, geo helpers, style loader, `IncidentMap`, legend. |
| `components/dispatch/*` | Header, connection indicator, queue badge, paused banner, user menu, replay slots, queue panel. |
| `components/ui/*` | `Popover`, `Menu`, `Sheet`, `SegmentedControl`. |

## File locations

| File | Location |
|---|---|
| `session_token.py`, `rate_limit.py` | `backend/app/security/` (new package) |
| `auth.py`, `incidents.py`, `queue_status.py`, `extraction_pause.py` | `backend/app/domain/` |
| `auth_manager.py`, `incident_query_manager.py`, `queue_status_manager.py` | `backend/app/managers/` |
| `incident_read_repository.py`, `incident_event_repository.py`, `queue_job_repository.py` | `backend/app/repositories/` |
| `hub.py`, `sse.py` | `backend/app/stream/` (new package) |
| `auth.py`, `incidents.py`, `stream.py`, `queue.py` | `backend/app/api/routers/` and `backend/app/api/schemas/` |
| `web.py` | `backend/app/` |
| `seed_load.py` | `backend/app/scripts/` |
| `0007_incident_events_cursor_index.py` | `backend/migrations/versions/` |
| Tests | `backend/tests/test_*.py` |
| Frontend | `frontend/src/{types,lib,api,hooks,routes/dispatch,components/{incidents,map,dispatch,ui}}/` with a co-located `*.test.ts(x)` and `*.module.css` |

## Files to change

| File | What changes | Why |
|---|---|---|
| `backend/app/config.py` | New settings (task 1) | Auth, stream, map, serving |
| `backend/app/main.py` | Include the auth, incidents, stream and queue routers; hub lifespan; `mount_frontend` last | Wiring |
| `backend/app/api/deps.py` | `require_dispatcher`, managers, limiter, hub, `PriorityScale`, `ExtractionPauseReader` providers | Wiring |
| `backend/app/models/incidents.py` | The new `IncidentEvent` index | Drift test |
| `backend/pyproject.toml`, `backend/uv.lock` | Add `itsdangerous` | Session cookie |
| `backend/tests/factories.py` | `seed_incident(...)` builder (incident + reports + links + extractions + `create` event) | Read-model tests |
| `.env.example` | New settings with safe dev values | Setup |
| `frontend/package.json`, `package-lock.json` | Add `@tanstack/react-query` | Server state |
| Feature 2's router file (likely `frontend/src/App.tsx`) | `/dispatch/*` element → lazy `DispatchRoutes` | Code splitting |
| `README.md`, `CLAUDE.md` | Dispatcher login, new settings, the load seeder, the manual checks | Docs (task 60) |
| `.planning/epics/disaster-damage-triage.md` | Feature 4 → planned/in progress | Epic tracking, at build time |

**Migration chain:** migration `0007` sets `down_revision` to the newest migration present **at build time** (0005 or 0006 if Features 2/3 have landed, else 0004). Relink it if another feature's migration merges first; `tests/test_migrations.py` round-trips the chain and catches a fork (two heads).

---

## Tasks

Each task is one commit and writes its tests first where there's logic. At most 3 files per task. **Stated exceptions:** a one-line router `include` in `app/main.py`, a provider function in `app/api/deps.py`, and generated lock files don't count toward the 3. Effort marks: S ≈ 30 min, M ≈ 1 h, L ≈ 2 h.

**Week-1 slice** (needed for the checkpoint) is marked **W1**. **Defer first** items are marked **D1…D6** in the order they should be cut.

### Phase 1: Backend auth (no dependencies)

| # | Task | Files | Test | Size |
|---|---|---|---|---|
| 1 | Settings: `DISPATCHER_PASSWORD` (optional), `SESSION_SECRET` (optional, min 32 chars when set), `SESSION_TTL_H=12`, `LOGIN_RATE_LIMIT_PER_MIN=5`, `COOKIE_SECURE=false`, `MAP_MAX_INCIDENTS=2000`, `STREAM_POLL_INTERVAL_S=1`, `STREAM_STATS_INTERVAL_S=5`, `STREAM_HEARTBEAT_S=15`, `STREAM_BUFFER_SIZE=1000`, `STREAM_RETRY_MS=3000`, `STREAM_LOOKBACK_S=5`, `STREAM_BATCH_LIMIT=1000`, `FRONTEND_DIST_DIR` (optional) | `app/config.py`, `tests/test_config.py`, `.env.example` | Defaults load; env overrides; a 10-char `SESSION_SECRET` is rejected; `STREAM_LOOKBACK_S` must be ≥ 0 | S · W1 |
| 2 | `session_token.sign(payload, now)` / `verify(token, now)` → `DispatcherSession(display_name, issued_at, expires_at)` or `None` for tampered, expired, or wrong-secret tokens; add `itsdangerous` | `app/security/session_token.py`, `tests/test_session_token.py`, `pyproject.toml` (+ `uv.lock`) | Round trip; tampered → None; expired by 1 s → None; other secret → None; `expires_at` = issued + TTL | S · W1 |
| 3 | `SlidingWindowLimiter(limit, window_s, clock, max_keys=10_000)`: `hit(key) -> Allowed | Limited(retry_after_s)`; oldest keys evicted past `max_keys` | `app/security/rate_limit.py`, `tests/test_rate_limit.py` | 5 allowed, 6th limited with `retry_after_s`; allowed again after the window; keys independent; eviction keeps memory bounded. **Skip if Feature 2 already built one; reuse it.** | S · W1 |
| 4 | `AuthManager.login(password, display_name, client_ip)`: limiter first (every attempt counts), `hmac.compare_digest` on UTF-8 bytes, display name trimmed and 1–40 chars, disabled when password or secret unset; `read(token)` | `app/managers/auth_manager.py`, `app/domain/auth.py`, `tests/test_auth_manager.py` | Right password → session; wrong → `INVALID_PASSWORD`; 6th attempt → `RATE_LIMITED` even with the right password; blank or 41-char name → validation error; unset password → `LOGIN_DISABLED` | M · W1 |
| 5 | `require_dispatcher` dependency (cookie `dispatch_session` → session, else `ApiError(401, UNAUTHENTICATED, "Sign in to continue.")`), plus `get_auth_manager` and a process-wide limiter in `deps.py` | `app/api/deps.py`, `tests/test_require_dispatcher.py` | A tiny app with one guarded route: no cookie, garbage, expired → 401 in the contract shape; valid → 200 with the name | S · W1 |
| 6 | Auth router and schemas: login sets `HttpOnly; SameSite=Lax; Path=/; Max-Age`, `Secure` when `COOKIE_SECURE`; 429 adds `Retry-After`; logout → 204 and clears the cookie (works without a session); `me` guarded. Client IP from `request.client.host` (uvicorn runs with `--proxy-headers`; see *Risks*) | `app/api/routers/auth.py`, `app/api/schemas/auth.py`, `tests/test_auth_api.py` | Spec happy path (login → cookie → `me` → 200); 401 `INVALID_PASSWORD` copy; 6th attempt 429 `RATE_LIMITED` with `Retry-After`; 422 for a missing name; cookie flags asserted; logout clears; `me` after logout → 401 | M · W1 |

### Phase 2: Incident read API (depends on 5; 7 is independent)

| # | Task | Files | Test | Size |
|---|---|---|---|---|
| 7 | Migration 0007: `CREATE INDEX idx_incident_events_created_at_id ON incident_events (created_at, id)`; downgrade drops it; matching `Index` on the model | `migrations/versions/0007_incident_events_cursor_index.py`, `app/models/incidents.py`, `tests/test_schema_incidents.py` | Index exists after upgrade; existing round-trip and drift tests stay green | S · W1 |
| 8 | Domain: `IncidentFilter` (`damage_types: list[DamageType | "unclassified"]`, `statuses` default `[open]`, `min_priority` 0–100, `include_unranked=False`), `IncidentSort` (exactly one of `priority`, `updated_at`, `created_at` → `asc|desc`), `PriorityBand`, `priority_band(n | None)`, `BAND_HIGH_MIN=70`, `BAND_MEDIUM_MIN=40`, `is_capped(reasons, max_score)`, result dataclasses, `PriorityScale` protocol with `DefaultPriorityScale(100)` | `app/domain/incidents.py`, `tests/test_incident_domain.py` | Boundary table: None→None, 0/39→low, 40/69→medium, 70/100→high; `is_capped` true only when the sum exceeds `max_score`; empty reasons → False | S · W1 |
| 9 | Factory `seed_incident(session, *, priority, damage_type, status, centroid, radius_m, reasons, reports=[ReportSpec(received_at, location, accuracy, source, extraction_raw_output, extraction_status)])` writing the incident, reports, extractions, links and a `create` event | `tests/factories.py`, `tests/test_factories.py` | One call builds a consistent incident; soft-deleted links are supported for the "inactive report" cases | S · W1 |
| 10 | `IncidentReadRepository.list(filter, sort, offset, limit)` on a `matching` CTE: `deleted_at IS NULL`; status filter; types with `unclassified` ↔ `damage_type IS NULL`; `min_priority` with `include_unranked` rule; default sort `priority DESC NULLS LAST`, then oldest first active-report `received_at`, then `id` (see *Spec issues* 3); other sorts with `id` tie-break | `app/repositories/incident_read_repository.py`, `tests/test_incident_read_repository.py` | Default sort with null priorities last; each filter alone and combined; `["unclassified"]` → only null types; `["unclassified","flooding"]` → both; `min_priority=40` excludes nulls unless `include_unranked`; with no `min_priority` nulls are included last; merged and soft-deleted excluded by default; pages 0–1 and 2–3 don't overlap | L · W1 |
| 11 | `counts(filter)` from the same CTE with aggregate `FILTER`s: `total`, `high`, `medium`, `low`, `not_ranked`, `not_ranked_hidden` (null-priority rows the `min_priority` rule removed), `may_be_emergency` | same 2 files | `high+medium+low+not_ranked = total`; paging ignored; `not_ranked_hidden` = 3 with `min_priority=40`, `include_unranked=false`, and 0 when true; `may_be_emergency` counts flagged incidents | M · W1 |
| 12 | Derived fields with `LATERAL`: current extraction = newest **succeeded** row per report; `summary` from the incident's most recent active report by `received_at`; `people_in_danger` if any active report's current extraction has `raw_output->>'people_in_danger' = 'true'`; `location_source` = source of the most precise active report in `report_effective_locations` (nulls last), `none` when the centroid is null | same 2 files | A newer failed extraction doesn't replace the succeeded one; an unlinked (soft-deleted link) report's flag is ignored; summary follows the newest report; GPS ±8 beats EXIF ±50; no centroid → `none` | M · W1 |
| 13 | `map(filter, cap)`: located rows only, `priority DESC NULLS LAST, id`, `LIMIT cap + 1` → `(items, truncated)` | same 2 files | Null centroid left out; cap 3 of 5 → top 3 by priority and `truncated=true`; exactly 3 → `false` | S · W1 |
| 14 | `IncidentQueryManager.list(...)` → `IncidentListResult(items, counts, total, offset, limit, has_more)`; `map(...)` → `IncidentMapResult`; adds `priority_band`, `priority_capped` (via `PriorityScale`), keeps reasons in stored order | `app/managers/incident_query_manager.py`, `tests/test_incident_query_manager.py` | `has_more` at the boundary; `total == counts.total`; capped with `max_score=100` and reasons summing to 112; band null for null priority; `version` passes through | S · W1 |
| 15 | Schemas and router for `/incidents/list` and `/incidents/map`, both `Depends(require_dispatcher)`; `limit` 1–200 (default 50), `offset ≥ 0`, unknown enum or sort key → 422 `VALIDATION_ERROR`; `IncidentListResponse.from_result` | `app/api/schemas/incidents.py`, `app/api/routers/incidents.py`, `tests/test_incidents_api.py` | No cookie → 401 on both; `limit` 0 and 201 → 422; `damage_types: ["bogus"]` → 422; two sort keys → 422; full response shape matches the spec example (snake_case, `Z` timestamps, `counts`, `priority_reasons`, `priority_capped`, `location_source`); map response shape | M · W1 |
| 16 | **Every-endpoint auth guard:** walks `app.routes` under `/api/v1` and asserts 401 without a cookie for everything except an explicit public allowlist (`/health`, `/auth/login`, `/auth/logout`, and Feature 2's `/config`, `/reports`, `/intake/check`, `/reports/status`) | `tests/test_dispatcher_auth_guard.py` | Fails when a future dispatcher route forgets `require_dispatcher`; the stream is included once task 23 lands | S · W1 |

### Phase 3: Live stream (depends on 7, 5)

| # | Task | Files | Test | Size |
|---|---|---|---|---|
| 17 | `IncidentEventRepository.after(cursor, lookback_s, limit)` → rows `(incident_id, created_at, id)` with `created_at > cursor_ts − lookback`, ordered `created_at, id`; `db_now()` | `app/repositories/incident_event_repository.py`, `tests/test_incident_event_repository.py` | Returns only rows inside the window; ordering; `limit` respected; uses the new index (`EXPLAIN` mentions `idx_incident_events_created_at_id`) | S · W1 |
| 18 | `QueueStatus(pending, processing, done, failed, extraction_paused, reason, resumes_at)`; `ExtractionPauseReader` protocol + `NeverPausedReader`; `QueueStatusManager.status()` combining `Queue.stats()` (stays `dict[str, int]`) and the reader. The `queue.stats` payload is the four counts plus `extraction_paused`, `reason` (`daily_budget` \| `rate_limit` \| null) and `resumes_at` (ISO 8601 with `Z`, or null) | `app/domain/queue_status.py`, `app/managers/queue_status_manager.py`, `tests/test_queue_status_manager.py` | All four counts present; a fake paused reader surfaces the `reason` code and `resumes_at`; not paused → `reason` and `resumes_at` are null (keys always present) | S · W1 |
| 18b | `RepositoryPauseReader` wrapping Feature 3's `ExtractionPauseRepository`, swapped in as the `deps.py` provider. **Waits for Feature 3's migration 0006** | `app/managers/queue_status_manager.py`, `tests/test_queue_status_manager.py` | Against real Postgres: no `extraction_pause` row → not paused; a row with `daily_budget` and a future `resumes_at` → paused with both; a past `resumes_at` → not paused (Feature 3's expiry, checked end to end) | S · W2 |
| 19 | `sse.format_event(name, data, id=None)`, `format_comment("ping")`, `format_retry(ms)`; JSON compact, UTF-8, multi-line data split per line | `app/stream/sse.py`, `tests/test_sse.py` | Exact bytes for each frame kind, matching the spec's example; a newline inside data never breaks framing | S · W1 |
| 20 | `StreamHub` core (no background loop yet): `subscribe() -> Subscriber`, `unsubscribe()`, `poll_once()` reads events, drops seen IDs (bounded LRU of `STREAM_BATCH_LIMIT × 4`), advances the cursor to the newest row, **groups by `incident_id`**, and puts one `incident.updated` per incident in every subscriber's `asyncio.Queue(maxsize=STREAM_BUFFER_SIZE)`; a full queue marks that subscriber `overflowed` and closes it; cursor starts at the DB's `now()` on first subscribe; `id:` is `created_at|event_id` of the newest event for that incident | `app/stream/hub.py`, `tests/test_stream_hub.py` | 100 events for one incident → 1 message; events before the first subscribe aren't sent; an event committed with an **older** `created_at` after the cursor moved is still delivered (lookback); the same event isn't delivered twice; buffer size 2 + 3 messages → that subscriber overflowed and closed, a second subscriber still gets all 3; 2 subscribers → 1 query per `poll_once` (statement counter via SQLAlchemy `before_cursor_execute`) | L · W1 |
| 21 | Hub lifecycle: one background task started on first subscribe; each tick runs `poll_once`; every `STREAM_STATS_INTERVAL_S` reads `QueueStatusManager.status()` and broadcasts `queue.stats` only if it changed; caches the latest stats so new subscribers get it **immediately**; heartbeats are per subscriber (task 23); `aclose()` from the FastAPI lifespan ends every subscriber; DB errors are logged and retried next tick without killing the loop | `app/stream/hub.py`, `tests/test_stream_hub_lifecycle.py`, `app/main.py` (lifespan) | Two subscribers → one background task; a new subscriber's first message is `queue.stats`; unchanged stats aren't re-sent; changed stats are; a raising repository doesn't stop later ticks; `aclose()` ends subscriber iterators (short intervals, real DB) | M · W1 |
| 22 | Hub provider in `deps.py` (one per app, created in the lifespan and stored on `app.state`) | `app/api/deps.py` | Covered by 23 | S · W1 |
| 23 | `GET /stream`: `Depends(require_dispatcher)`, `StreamingResponse(media_type="text/event-stream")` with `Cache-Control: no-cache`, `X-Accel-Buffering: no`; generator writes `retry:`, then queue messages, a `: ping` every `STREAM_HEARTBEAT_S` of silence, stops on overflow, client disconnect or hub close | `app/api/routers/stream.py`, `tests/test_stream_api.py` | 401 without a cookie (plain `TestClient`); **real-server test**: start uvicorn in a thread on a free port with short intervals, open the stream with `httpx.stream` and the cookie, read frames: `retry: 3000` first, `queue.stats` second, then insert an `incident_events` row and receive `incident.updated` for it within 2 poll intervals; heartbeat arrives with a 0.2 s heartbeat setting; headers asserted | L · W1 |

### Phase 4: Queue list and same-origin serving (independent of Phase 3)

| # | Task | Files | Test | Size |
|---|---|---|---|---|
| 24 | `QueueJobRepository.failed(offset, limit)` → `job_id, report_id (payload->>'report_id'), attempts, last_error, updated_at`, newest first, plus total; `QueueStatusManager.failed_jobs(...)` | `app/repositories/queue_job_repository.py`, `app/managers/queue_status_manager.py`, `tests/test_queue_job_repository.py` | Only `failed` rows; newest first; paging fields; a payload without `report_id` gives null | S · **D1** |
| 25 | `POST /queue/failed/list` router and schema, guarded, standard list response | `app/api/routers/queue.py`, `app/api/schemas/queue.py`, `tests/test_queue_failed_api.py` | 401; 422 on `limit` 0/201; shape | S · **D1** |
| 26 | `mount_frontend(app, dist_dir)`: serves `/assets/*` (immutable cache), and `index.html` (`no-cache`) for every GET that isn't `/api/*` or `/media/*` and has no file match; does nothing when `FRONTEND_DIST_DIR` is unset or missing; mounted **last** in `create_app` | `app/web.py`, `tests/test_web_serving.py` (+ `main.py` one line) | Against a temp dist dir: `/dispatch`, `/dispatch/login?next=…` and `/report` return the index; `/assets/x.js` returns the file; `/api/v1/nope` stays a JSON 404 in the error shape; `/media/...` isn't shadowed; unset dir → `/` is 404 | M |

### Phase 5: Frontend foundations (depends on Feature 2's foundations)

| # | Task | Files | Test | Size |
|---|---|---|---|---|
| 27 | Add `@tanstack/react-query`; `types/incident.ts` exactly as the spec's *Types* plus `DamageTypeFilter = DamageType | 'unclassified'`, `includeUnranked`, `QueueStats` with the paused fields, `FailedJob` | `frontend/package.json` (+ lock), `src/types/incident.ts` | `npm run build` passes | S · W1 |
| 28 | `lib/priority.ts`: `priorityBand(n | null)`, `BAND_LABEL` ("High", "Medium", "Low", "Not ranked"), icon names, CSS class per band | `src/lib/priority.ts`, `src/lib/priority.test.ts` | The same boundary table as task 8 (`priorityBand(69)` medium, `70` high, `39` low, `40` medium, `null` null) | S · W1 |
| 29 | `api/auth.ts` (`login`, `logout`, `me`), `api/incidents.ts` (`listIncidents`, `mapIncidents`), `api/queue.ts` (`failedJobs`) on Feature 2's client | `src/api/auth.ts`, `src/api/incidents.ts`, `src/api/incidents.test.ts` | Request bodies are snake_case (`damage_types`, `include_unranked`, `min_priority`); responses camelCase; `ApiError` with status 401/429 is surfaced | S · W1 |
| 30 | `api/stream.ts`: `openStream({ onIncidentUpdated, onQueueStats, onStateChange, onReconnected })` around `EventSource`; states `connecting → live`; an error → `reconnecting` (the browser retries after `retry: 3000`); 3 consecutive failures → close and `offline` with `reconnect()`; on each error calls `me()` and, on 401, emits `unauthenticated` | `src/api/stream.ts`, `src/api/stream.test.ts` | With a fake `EventSource`: state sequence; `queue.stats` JSON parsed to camelCase; 3 errors → offline and closed; `reconnect()` reopens; a 401 from `me` → `unauthenticated` and no further retries; `onReconnected` fires on the second `open`, not the first | M · W1 |
| 31 | `lib/refreshScheduler.ts`: `createRefreshScheduler({ intervalMs: 1000, onFlush, now })` → `add(id)`, `dispose()`; first event flushes after at most 1 s, then at most once per interval while events keep coming; flush passes the collected ID set | `src/lib/refreshScheduler.ts`, `src/lib/refreshScheduler.test.ts` | Fake timers: 20 events in 1 s → **exactly one** flush with 20 IDs; events every 100 ms for 5 s → 5 flushes, never 0; every event is flushed within 1 s of arriving; `dispose()` cancels | S · W1 |
| 32 | `lib/listHold.ts`: `shouldHoldList({ focusInList, lastPointerMoveAt, lastTouchAt }, now, idleMs = 10_000)`; `computeAnchoredScrollTop({ prevRowTop, prevScrollTop, nextRowTop })`; `pickAnchor(selectedId, hoveredId)` | `src/lib/listHold.ts`, `src/lib/listHold.test.ts` | Holds with focus; holds 9,999 ms after a pointer move and releases at 10,000; same for touch; a pointer parked for 10 s with no movement doesn't hold; no inputs (scroll position only) → never holds; anchored scrollTop keeps the row's viewport offset when rows are inserted above (+3 rows × 76 px) and removed above; selected beats hovered | S |
| 33 | `lib/listChanges.ts`: `diffForTags(prevItems, nextItems)` → `{ tags: Map<id, Tag>, collapsed: number | null, newHigh: number }`; meaningful = new, band change, or a move of ≥ 3 places; above 5 changes → no tags, `collapsed = count`; `describeTag(tag)` → "Updated: new", "Updated: now 82 High (was 55 Medium)", "Updated: moved up 4" | `src/lib/listChanges.ts`, `src/lib/listChanges.test.ts` | Move of 2 → no tag; 3 → tag; priority 55 → 60 (same band) → no tag; 55 → 72 → band tag with words; 6 changes → collapsed 6, no tags; `newHigh` counts only new High rows | S |
| 34 | `lib/filterParams.ts`: `parseFilter(URLSearchParams)` and `toSearch(filter)`; defaults are omitted from the URL; unknown values are dropped; `activeFilterCount` | `src/lib/filterParams.ts`, `src/lib/filterParams.test.ts` | Round trip; default → empty search; `?types=bogus` ignored; `?min=55` (not 0/40/70) → default; count of non-default filters | S |

### Phase 6: Login and session (depends on 29)

| # | Task | Files | Test | Size |
|---|---|---|---|---|
| 35 | `LoginPage` per Screen A: name (`autocomplete="name"`, 1–40), password with Show/Hide, "Signing in…" with `aria-busy`; 401 → inline error with `aria-invalid` + `aria-describedby`, name kept, password cleared and focused; 429 → `aria-disabled` button with a countdown from `Retry-After` (screen readers hear start and "You can try again now"); `?reason=expired` → the neutral line; > 5 s pending → waking line; success → `next` or `/dispatch`; demo footer | `src/routes/dispatch/LoginPage.tsx`, `LoginPage.module.css`, `LoginPage.test.tsx` | Each state with a mocked API and fake timers; `next` with filters is followed; an off-site `next` (`//evil`) is ignored | M · W1 |
| 36 | `useSession()` (TanStack query on `me`) and `RequireSession`: loading → skeleton; 401 → `<Navigate to="/dispatch/login?next=<path+search>&reason=expired">` (reason only if a session existed in this tab); provides `displayName` | `src/hooks/useSession.ts`, `src/routes/dispatch/RequireSession.tsx`, `RequireSession.test.tsx` | 401 redirect keeps the filter query; first visit has no `reason`; success renders children | S · W1 |
| 37 | `DispatchRoutes` (QueryClient provider, `login`, guarded index), lazy-loaded from Feature 2's router | `src/routes/dispatch/DispatchRoutes.tsx`, Feature 2's router file, `DispatchRoutes.test.tsx` | `/dispatch` without a session lands on login; `/report` doesn't import `maplibre-gl` (assert with a module mock that throws if loaded) | S · W1 |

### Phase 7: List track (depends on 27–34; parallel with Phase 8)

| # | Task | Files | Test | Size |
|---|---|---|---|---|
| 38 | Shared bits: `PriorityBadge` (fixed width, number over word, band icon), `DamageTypeLabel` (Lucide icon + label, Unclassified), `EmergencyFlag` (outlined chip), `LocationText` ("±12 m · GPS", "from photo", "pin placed", "landmark", "Location unknown") | `src/components/incidents/IncidentBits.tsx`, `IncidentBits.module.css`, `IncidentBits.test.tsx` | Every band shows word + number; Not ranked shows "…"; each location source string; badge never contains "(capped)" | S · W1 |
| 39 | `IncidentRow`: three lines per the design, line 3 order (flag, first reason, "+N more", location, "(capped)", age), selected style, updated tag slot; accessible name builder `rowAccessibleName(item)` | `src/components/incidents/IncidentRow.tsx`, `IncidentRow.module.css`, `IncidentRow.test.tsx` | Accessible name equals the design example; Not ranked row starts line 3 with "Not ranked yet"; location unknown shows `MapPinOff` text; capped text on line 3 only | M · W1 |
| 40 | `IncidentList` listbox: `role="listbox"` with only `role="option"` children, `aria-activedescendant`, ↑/↓ and `j`/`k` move, `Space` selects, `Enter` opens (navigates to `/dispatch/incident?id=`), Home/End, selected row scrolls into view without moving focus when selection comes from the map | `src/components/incidents/IncidentList.tsx`, `IncidentList.module.css`, `IncidentList.test.tsx` | **Listbox keyboard model:** each key with Testing Library `user-event`; no wrap past the ends; `aria-selected` follows Space, not arrow movement; Enter navigates; external selection doesn't steal focus | M · W1 |
| 41 | `IncidentListPanel` states (map-free): 8 skeleton rows with `aria-busy`, waking line after 5 s, empty none (`CircleCheck` + link to `/report`), empty filtered (+ Clear filters), unranked-hidden line with "Show them", error with Retry and stale rows at `--opacity-locked` + "Showing data from 14:32", "Show 50 more (87 left)", "That's all 137 incidents."; the pill, unranked line and Show more sit outside the listbox | `src/components/incidents/IncidentListPanel.tsx`, `IncidentListPanel.module.css`, `IncidentListPanel.test.tsx` | **Map-free list states:** each state renders from props alone (no map, no stream); the listbox contains only options in every state | M · W1 (first load, populated, empty, error); rest W2 |
| 42 | `useHeldList(items, ...)`: tracks focus, pointer moves and touches on the list element, uses `shouldHoldList` and `diffForTags`, keeps the shown snapshot while held, collects pending changes, exposes the pill text ("4 updates · 1 new High — show", "23 incidents updated — show"), `apply()` with anchored scroll in `useLayoutEffect`, auto-apply when the hold ends; tags on frozen rows persist until applied, else 5 s | `src/hooks/useHeldList.ts`, `src/components/incidents/HeldPill.tsx`, `useHeldList.test.tsx` | Fake timers: focus holds and blur applies; pointer move then 10 s idle auto-applies; selected row's offset is unchanged after apply (jsdom `offsetTop` stubbed); new High is counted in the pill; unheld list shows the collapsed quiet line for 5 s | L |
| 43 | `IncidentFilters` (collapsed line "Filters: All types · Open · All priorities" / "Filters (2): … " with Edit and Clear; expanded panel with five type checkboxes, status select "Open" / "Closed" / "Open and closed", priority `SegmentedControl` All / Medium and up / High only, Done) writing to the URL via `filterParams`; desktop expands in place and collapses on Done or focus leaving | `src/components/incidents/IncidentFilters.tsx`, `src/components/ui/SegmentedControl.tsx`, `IncidentFilters.test.tsx` | Changing each control updates the URL and the query key; Clear resets; segmented control is a radio group with arrow keys; collapsed text with the active count | M · W1 (type + priority only); status select W2 |
| 44 | `SummaryLine` from `counts`: "37 matching · 5 high · 3 not ranked · 1 may be an emergency" (zero parts omitted, "1 may be an emergency" wording) | `src/components/incidents/SummaryLine.tsx`, `SummaryLine.test.tsx` | Copy for zero, singular and plural cases; updates while the list is held | S |
| 45 | `useIncidentData(filter)`: infinite list (`['incidents','list',filter]`, pages of 50, flattened and deduped by id) and map (`['incidents','map',filter]`), `placeholderData: keepPreviousData`, `lastSuccessAt`; `useIncidentStream()` wires `openStream` → `refreshScheduler` → `invalidateQueries(['incidents'])`, refetches both on `onReconnected` and only then reports `live`, navigates to login on `unauthenticated` | `src/hooks/useIncidentData.ts`, `src/hooks/useIncidentStream.ts`, `useIncidentStream.test.tsx` | Several `incident.updated` within 1 s → exactly one refetch of each query; reconnect → both refetched and state `live` after they resolve; `unauthenticated` → login with `reason=expired`; duplicate id across pages appears once | M · W1 |

### Phase 8: Map track (depends on 27–28; parallel with Phase 7)

| # | Task | Files | Test | Size |
|---|---|---|---|---|
| 46 | `MapView` interface (`setIncidents`, `setCircles`, `select`, `easeTo/jumpTo`, `fitBounds`, `setPadding`, `getViewport`, events `pinClick`, `clusterClick`, `moveEnd`, `tilesFailed`, `ready`) and geo helpers: `toPinFeatures(points)`, `circlePolygon(lon, lat, radiusM, steps=48)`, `circlesInView(points, bounds, zoom)` (empty below 14) | `src/components/map/mapView.ts`, `src/components/map/geo.ts`, `src/components/map/geo.test.ts` | A 100 m circle's vertices are 100 m ± 1 m from the centre (haversine); closed ring; below zoom 14 → no circles; out-of-view points skipped; null radius skipped | S · W1 |
| 47 | `pinImages.ts`: `pinImageId(band, priority)`, `drawPin(ctx, band, label, pixelRatio)` (square / diamond / circle / white circle with dotted `--border-thick` border, 1 px `--color-text` stroke, `--text-pin` number), `drawCluster(ctx, count, band)`; colours read once from CSS custom properties | `src/components/map/pinImages.ts`, `src/components/map/pinImages.test.ts` | With a recording fake 2D context: each band draws its own path (diamond = 4 `lineTo`s rotated 45°), Not ranked uses `setLineDash` and "…", high 100 fits, stroke always drawn; ids parse back | M · W1 |
| 48 | `loadStyle(url, { timeoutMs: 5000 })` → `{ style, tilesAvailable }` with the fallback background-only style; and `maplibreMapView.ts`: one clustered GeoJSON source (`clusterMaxZoom: 14`, `clusterRadius: 50`, `clusterProperties: { maxRank: ['max', bandRank] }`), symbol layers using `icon-image` ids, `styleimagemissing` → `drawPin/drawCluster` → `addImage`, circle source with fill (`--opacity-uncertainty`) and line layers under the pins, selected layer on top, `setData` only (no rebuild), 44 × 44 px `queryRenderedFeatures` hit box choosing the nearest, `error` on tile sources → `tilesFailed`, `jumpTo` under reduced motion | `src/components/map/loadStyle.ts`, `src/components/map/maplibreMapView.ts`, `src/components/map/loadStyle.test.ts` | `loadStyle`: timeout and network error → fallback with `tilesAvailable=false`; 200 → the fetched style. `maplibreMapView` is checked manually (M1–M6) | L · W1 |
| 49 | `IncidentMap`: creates the view through an injectable factory, fits `TOWN_BBOX` from Feature 2's `/config`, overlays (`LoaderCircle` "Loading incidents…", truncated notice "Showing the top 2,000 incidents by priority. The list has all 2,314.", tiles notice), notice order, `aria-label="Incident map"` region with `tabIndex=0`, recompute circles on `moveEnd` and on data change, selection sync | `src/components/map/IncidentMap.tsx`, `IncidentMap.module.css`, `IncidentMap.test.tsx` | With a fake `MapView`: data change → one `setIncidents` call (never re-created); circles recomputed on `moveEnd`; truncated and tiles notices in the right order; pin click → `onSelect(id)`; selection prop → `view.select` | M · W1 |
| 50 | `MapLegend`: four silhouettes with words plus "Shaded circle: how far off the location may be"; collapsible; open the first time per browser, then remembers (`localStorage`) | `src/components/map/MapLegend.tsx`, `MapLegend.module.css`, `MapLegend.test.tsx` | Starts open with empty storage; closed state remembered; toggle has an accessible name | S · **D4** |

### Phase 9: Page assembly (depends on Phases 6–8)

| # | Task | Files | Test | Size |
|---|---|---|---|---|
| 51 | `ConnectionIndicator` (Live `Radio` / Reconnecting… `RefreshCw` / "Offline · data from 14:32" `CloudOff` + **Reconnect**; polite announcement on change, not the first Live) and `DispatchHeader` (title "Damage Triage · Pleasanton" from `/config`, slots for queue badge, replay chip and user menu) | `src/components/dispatch/DispatchHeader.tsx`, `src/components/dispatch/ConnectionIndicator.tsx`, `DispatchHeader.test.tsx` | Each state shows icon + word; Reconnect calls `reconnect`; first Live not announced, later changes are | S · W1 |
| 52 | `QueueBadge` ("3 waiting · 2 failed", "Nothing waiting · 2 failed", "3 waiting", "All reports processed"; failed in danger colour only when > 0; "…" before the first stats) and `PausedBanner` mapping the `reason` code to copy: `daily_budget` → "Extraction is paused: daily model limit reached. Reports are saved and will be processed when it resumes" (the design's wording) plus " (about 17:00)." in local time only with `resumesAt`; `rate_limit` → "Extraction is slowed: per-minute model limit reached. Reports are saved and will be processed shortly."; an unknown code → "Extraction is paused. Reports are saved and will be processed when it resumes." Not dismissible | `src/components/dispatch/QueueBadge.tsx`, `src/components/dispatch/PausedBanner.tsx`, `QueueStatus.test.tsx` | All four badge texts; banner hidden when not paused; copy for each reason code and an unknown one; time shown only with `resumesAt` | S · W1 (badge); banner W2 |
| 53 | `Menu` primitive (button + menu, arrow keys, Esc returns focus) and the user menu ("Sam ▾": `ReplayMenuSlot` then **Sign out**, which calls logout, clears the query cache and goes to login) | `src/components/ui/Menu.tsx`, `src/components/dispatch/UserMenu.tsx`, `UserMenu.test.tsx` | Keyboard model; sign out flow; the replay slot renders nothing | S |
| 54 | `useAnnouncer()`: one polite live region; `announceNew(items)` groups new incidents at most once every 5 s and always includes a new High; `announce(text)` for pill and status messages | `src/hooks/useAnnouncer.ts`, `useAnnouncer.test.tsx` | Fake timers: 30 new in 5 s → one message; a High arriving inside the window is in the next message; nothing assertive | S |
| 55 | `IncidentPreview` (floating at ≥ 1280 px, bottom sheet below 1100 px via `Sheet`): badge, type, flag + provenance line, summary, "Why it ranks here" with **all** reasons and right-aligned points, total "Priority 82" or "Priority 100 (capped from 112)", location · reports · updated time, "Closed" after the badge, **Open incident** (the only primary), `X` "Close preview", Esc closes and returns focus to the row or the map region; if the selected id is gone after a refresh → "This incident is no longer in this view." and the selection clears | `src/components/incidents/IncidentPreview.tsx`, `src/components/ui/Sheet.tsx`, `IncidentPreview.test.tsx` | All reasons in stored order; capped total; flag provenance only when flagged; closed state; Esc focus return (both origins); disappearance fallback | M · W1 (float only); sheet W2 |
| 56 | `DispatchPage`: layout per breakpoint (two columns ≥ 1100 px; stacked below with map `--map-h-tablet` / `--map-h-mobile`), tab order header → banner → filters → summary/pill → list → map → card, selection shared by list and map (Space pans if out of view; pin click selects without moving focus), held list wired, announcer wired, `ReplayChipSlot` in the header, demo footer | `src/routes/dispatch/DispatchPage.tsx`, `DispatchPage.module.css`, `DispatchPage.test.tsx` | With a fake `MapView` and mocked API: list selection calls `view.select` and pans; pin click selects the row and focus stays where it was; a refresh while held doesn't reorder rows but the summary and map update; an incident removed by refresh clears the selection | L · W1 (without hold and announcer, added in W2) |
| 57 | Mobile and tablet: compact header with `Menu` holding queue, replay and sign out (menu button shows the failed count); sticky bar "Filters (2)" + wrapped summary; filters in a `Sheet` drawer (mobile) or `Popover` (tablet) | `src/components/ui/Popover.tsx`, `src/components/dispatch/CompactHeader.tsx`, `CompactHeader.test.tsx` | Menu contents; failed count on the button; drawer and popover open, trap focus (drawer), Esc returns focus to Edit | M · **D3** (use the drawer at tablet width too) |

### Phase 10: Deferred, Feature-7 follow-up, and tooling

| # | Task | Files | Test | Size |
|---|---|---|---|---|
| 58 | Merged-away card (after Feature 7): when the selected id disappears, call `GET /api/v1/incident?id=`; if `redirectedFrom` is set → "This incident was merged into another one." + **View the merged incident**; closed → "Closed" | `src/api/incidents.ts`, `src/components/incidents/IncidentPreview.tsx`, `IncidentPreview.test.tsx` | Merged and closed responses; a 404 keeps the fallback text | S · built with Feature 7 |
| 59 | `seed_load --incidents 2000 [--unranked 10%] [--unlocated 2%]`: inserts incidents (with a report, link, extraction and `create` event each) spread across `TOWN_BBOX` with random priorities and reasons; refuses any database whose host isn't local (`localhost`, `127.0.0.1`); the seeding function takes an explicit engine so its test can target the test database | `app/scripts/seed_load.py`, `tests/test_seed_load.py` | 50 incidents seeded into the test DB with the expected mix; a non-local `DATABASE_URL` is refused; a second run adds more (not idempotent, documented) | S · W1 (needed for M4) |
| 60 | Docs: README "Dispatcher screen" (login settings, `seed_load`, manual checks M1–M8); CLAUDE.md commands for the new tests; `.env.example` comments | `README.md`, `CLAUDE.md`, `.env.example` | A fresh clone following the README logs in and sees seeded pins | S |
| 61 | Queue panel (Screen H): `Popover` under the badge, title "Report processing", counts line, up to 20 failures from `/queue/failed/list` with a short report id, time and `last_error`, "No failed reports.", Esc returns focus | `src/components/dispatch/QueuePanel.tsx`, `QueuePanel.module.css`, `QueuePanel.test.tsx` | Both states; error state; focus return | M · **D1** |
| 62 | Docked card (1100–1279 px): full-width strip, two columns, max 40% of the map, reasons scroll inside, **Open incident** pinned; `view.setPadding` so attribution and legend lift above the strip and the sheet | `IncidentPreview.tsx`, `IncidentPreview.module.css`, `IncidentPreview.test.tsx` | Padding set and cleared with the card; strip layout class at 1200 px (`matchMedia` mocked) | M · **D2** (until built, float the card from 1100 px) |
| 63 | `/` shortcut (only while focus is in the list or map region) focuses the filters' Edit button | `src/routes/dispatch/DispatchPage.tsx`, `DispatchPage.test.tsx` | `/` in the list focuses Edit; `/` typed in the filters' inputs does nothing | S · **D5** |
| 64 | Anchored apply polish: FLIP transition for rows around the anchor (instant under reduced motion) | `src/hooks/useHeldList.ts`, `useHeldList.test.tsx` | Reduced motion → no transition class | S · **D6** (the anchor itself is task 42 and is not deferrable) |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 1–6 (auth) ∥ 7–9 | Separate files; 7 is a migration with no app dependency |
| B | Backend track (1–26) ∥ frontend pure logic (28, 31–34) | The pure modules need only the spec's types, not the API |
| C | Phase 3 (stream) ∥ Phase 2 tasks 10–15 | Different files; both only need 7 and 5 |
| D | Phase 4 (24–26) ∥ Phase 3 | Independent |
| E | **List track (38–45) ∥ map track (46–50)** | Separate component trees; they meet only in 56 |
| F | 51–54 ∥ 55 | Independent components |

| Sequential | Depends on | Why |
|---|---|---|
| 2, 3 → 4 → 5 → 6 | 1 | Auth builds up |
| 9 → 10 → 11 → 12 → 13 → 14 → 15 → 16 | 5, 8 | Same repository file; 15 needs the guard |
| 17, 18, 19 → 20 → 21 → 22 → 23 | 7 | The hub builds on the repository, status and framing |
| 18b | 18, Feature 3's migration 0006 | Wraps Feature 3's repository |
| 27 → 29 → 30 | Feature 2 foundations | API modules need the shared client |
| 35 → 36 → 37 | 29 | Login before the guard and routes |
| 45 | 30, 31, 29 | Stream and scheduler |
| 48 → 49 | 46, 47 | The component uses the adapter |
| 56 | 37, 41, 42, 45, 49, 51, 52, 55 | Assembly |
| 58 | Feature 7's `GET /incident` | |
| 59 | 9's factory shape | Reuses the builder logic |

### Build order and the week-1 slice

The week-1 slice is about 20–24 hours on its own, which is more than one week at 15 h alongside Features 2 and 3. Build it in this order, so the checkpoint is reachable even if the week ends early:

1. **Backend minimum:** 1, 2, 4, 5, 6 (skip 3 by reusing Feature 2's limiter or a 10-line inline limiter), 7, 8, 9, 10, 13, 14, 15 (counts and derived fields, 11–12, can follow), 17–23.
2. **Frontend minimum:** 27–31, 35–37, 38–41 (basic states), 45, 46–49, 51, 52 (badge), 55 (float), 56 (no hold yet).
3. **Week 2:** 11, 12, 16, 26, 32–34, 42–44, 52 (banner), 53, 54, 57, 59, 60.
4. **Cut in order if time runs short:** D1 queue panel and its endpoint (24, 25, 61) → D2 docked card (62) → D3 tablet popover and compact header (57; mobile uses the drawer and a plain menu) → D4 legend memory (50; show a static legend) → D5 `/` shortcut (63) → D6 FLIP polish (64).

**Never cut:** held updates with the anchor (42), rule-based reasons on the card, the 401 handling, and the every-endpoint auth guard (16).

---

## Testing plan, mapped to the spec and design

### Spec edge cases

| # | Edge case | Test (task) |
|---|---|---|
| 1 | 500 reports in a minute | 20 (one message per incident per poll), 31 (≤ 1 flush/s, never starved), 45 (one refetch per burst), 49 (`setData`, never rebuilt); manual M5 (replay or `seed_load` trickle with the Performance panel) |
| 2 | Stream drops | 30 (reconnecting state, `onReconnected`), 45 (refetch both on reconnect), 23 (heartbeat sent); manual M3 (kill the API while connected) |
| 3 | Render asleep | 35 (waking line on login after 5 s), 41 (waking line in the list after 5 s); manual M8 on Render |
| 4 | Session expires mid-shift | 5, 15, 23 (401s), 30 (401 → `unauthenticated`), 36 (redirect with `next` and `reason=expired`), 35 (returns to `next` with filters), 34 (filters in the URL) |
| 5 | Incident with no location | 12 (`location_source = none`), 13 (left off the map), 39 ("Location unknown") |
| 6 | Incident with no priority | 10 (sorted last), 11 (`not_ranked`), 38 (Not ranked badge), 47 (dotted pin) |
| 7 | Merged away while selected | 55 (fallback card, selection clears), 56 (selection cleared on refresh), 58 (merged copy and link, with Feature 7) |
| 8 | More than 2000 open | 13 (`truncated`), 49 (notice copy); manual M4 with `seed_load --incidents 2300` |
| 9 | Two tabs | 20 (two subscribers, one query per poll), 21 (one background task) |
| 10 | Buffer overflow | 20 (overflowed subscriber closed, others unaffected), 23 (generator ends on overflow), 30/45 (client reconnects and refetches) |
| 11 | Tiles down | 48 (`loadStyle` fallback), 49 (notice), 47 (numbers drawn into images, no glyphs needed); manual M6 (block `tiles.openfreemap.org` in DevTools) |
| 12 | Password guessing | 3, 4, 6 (6th attempt 429 with `Retry-After`), 4 (`compare_digest`), 35 (countdown) |

### Spec testing criteria not covered above

| Criterion | Test (task) |
|---|---|
| Login → cookie → `me` → `/list` 200 | 6, 15 |
| Default sort, `total`, `has_more` | 10, 14 |
| Each filter narrows; non-overlapping pages | 10 |
| `/map` minimal fields, no null centroids | 13, 15 |
| Event → `incident.updated` within 2 poll intervals; `queue.stats` on connect | 23 (real server), 21 |
| `priorityBand` boundaries | 8, 28 |
| Filters update the query | 43 |
| Several events in 1 s → one refetch | 31, 45 |
| Every dispatcher endpoint 401, including the stream | 16 (route walk), 23 |
| 100 events, one incident → one message | 20 |
| 2 subscribers → 1 poller | 20, 21 |
| `limit` 0 / 201 → 422 | 15, 25 |
| `counts` sums and ignores paging | 11 |
| `include_unranked` / `not_ranked_hidden` | 10, 11 |
| `unclassified` alone and combined | 10 |
| `priority_capped` | 8, 14 |
| `shouldHoldList` and anchored apply | 32, 42 |
| Tags: meaningful only; collapse above 5 | 33, 42 |
| 2000-point render, no main-thread block over 200 ms | manual M4 |
| End to end (submit → pin in 3 s) | manual M7 (the week-1 checkpoint); Feature 11's Playwright if added |

### Design states

| Screen | State | Test (task) |
|---|---|---|
| A Login | default, signing in, wrong password, rate limited, session expired, server waking | 35 |
| B Header | live, reconnecting, offline | 51 |
| B | extraction paused (with and without `resumes_at`) | 52, 18 |
| B | replay running | slot only (53, 56); Feature 9 |
| B | user menu | 53 |
| C Filters | collapsed, expanded, active count | 43, 34 |
| D List | first load, populated, held, empty none, empty filtered, unranked hidden, error, end | 41, 42 |
| E Row | each band, not ranked, capped, location unknown, may be an emergency, selected, updated | 38, 39, 42 |
| F Map | loading, truncated, tiles unavailable, selected | 49 |
| F | pins, clusters, zoomed with circles | 46, 47 (logic); manual M1, M2 |
| G Card | default, capped, closed, merged away | 55, 58 |
| G | floating, docked, bottom sheet | 55, 62; manual M1 |
| H Queue panel | recent failures, none | 61 |
| Live updates | announcements grouped every 5 s, new High always included | 54 |
| Live updates | quiet collapsed line when unheld | 42 |

### Manual checks (recorded in the PR)

| # | Check |
|---|---|
| M1 | Layouts at 320, 375, 768, 1100, 1280, 1366 × 768 and 1440: no horizontal scroll; about 7 rows at 1366 × 768; card float/dock/sheet at the right widths; attribution visible |
| M2 | Pins in greyscale (DevTools rendering emulation): all four silhouettes distinguishable; 44 px hit box on a phone; clusters show count and top band |
| M3 | Kill and restart the API while `/dispatch` is open: Reconnecting… → Live, data refetched; stop it for good → Offline after 3 tries, Reconnect works |
| M4 | `seed_load --incidents 2300`: Performance trace while loading and panning: no long task over 200 ms; "Showing the top 2,000…" notice |
| M5 | A storm burst (Feature 9's replay, or `seed_load` inserting with events in a loop): ≤ 1 list refresh per second in the network panel, no flashing, announcements at most every 5 s |
| M6 | Block `tiles.openfreemap.org` (DevTools request blocking): pins with numbers on the sunken background and the notice |
| M7 | **Week-1 checkpoint** (below) |
| M8 | Hosted on Render: stream stays connected through the Cloudflare tunnel and Render for 10 minutes (heartbeats); waking copy appears on a cold start |
| M9 | Keyboard-only pass: tab order, listbox keys, Esc focus returns, `/` shortcut; VoiceOver reads a row's accessible name |

**Layers covered:** data (7, 10–13, 17, 24), business logic (2–4, 8, 14, 18, 20–21), API and integration (5, 6, 15, 16, 23, 25, 26), UI (28–57), processes (21, 23 real server), manual (M1–M9).

---

## Week-1 checkpoint: a phone photo from `/report` appears as a pin

Needs Feature 2 (intake, `/report`, `MediaStore`), Feature 3 (worker with `StandaloneMergeManager`; Gemini live mode, or Ollama) and this feature's W1 slice.

1. `make up`, start the real worker, and `cd frontend && npm run dev` (Vite proxies `/api`, including the stream).
2. `cloudflared tunnel --url http://localhost:5173` for an HTTPS URL (browser geolocation needs it). Add the tunnel host to Vite's `server.allowedHosts`.
3. On a laptop, open `https://<tunnel>/dispatch`, sign in with `DISPATCHER_PASSWORD` and a name. The header shows **Live** and "All reports processed".
4. On the phone, open `https://<tunnel>/report` in Pleasanton (or set a pin inside `TOWN_BBOX`), take a photo, send it.
5. Within seconds the queue badge shows "1 waiting", then the worker commits the placement; **a pin appears without reloading**, and a row appears in the list ("Not ranked yet" until Feature 6, if Feature 3's no-op writes `NULL`).
6. Select the row: the card shows the summary and "±N m · GPS".
7. Record the time from tapping Send to the pin appearing (goal: pin within 3 s of the worker's commit; the model call dominates the total).

If Feature 3 isn't ready by the end of week 1, show the stream half of the checkpoint instead: with `/dispatch` open, run `seed_load --incidents 1` and watch the pin appear live. Say plainly in the week-1 notes that the photo-to-pin path is waiting on Feature 3.

---

## Gate 2

**Architecture**
- [x] Follows the project's patterns: router → manager → repository; routers thin; managers return dataclasses, routers map to Pydantic schemas (`from_result`)
- [x] Pipeline code untouched; the stream reads `incident_events` and the queue only through `Queue.stats()` and a repository
- [x] Locations only through `report_effective_locations` and the incident's cached centroid (R4)
- [x] The screen never re-ranks: order comes from the server; bands are presentation only; `people_in_danger` is a flag (D7)
- [x] Components in the right directories (file locations table)
- [x] One migration (0007), hand-written, mirrored in the model, chain relinked at build time

**Task breakdown**
- [x] All files to change are listed
- [x] All new files are listed with locations
- [x] Each task touches at most 3 files (exceptions stated: router includes, `deps.py` providers, lock files)
- [x] Dependencies are clear, including on Features 2, 3, 6, 7 and 9
- [x] Parallel and sequential work are marked; the list and map tracks run in parallel
- [x] A week-1 slice and a cut order are marked

**Testing**
- [x] Data layer tests against real Postgres (7, 10–13, 17, 24)
- [x] Business logic tests (2–4, 8, 14, 18, 20, 21)
- [x] API and integration tests, including a real-server SSE test (6, 15, 16, 23, 25, 26)
- [x] UI tests with MapLibre behind a mocked adapter (28–57)
- [x] Every spec edge case and design state is mapped to a named test or a manual check

---

## Decisions made without asking

- **`SESSION_SECRET` and `DISPATCHER_PASSWORD` have no defaults.** When either is unset, login returns 503 `LOGIN_DISABLED`; `/health` and the resident side keep working. `.env.example` has dev values. Alternative: a default secret. Why: a forgotten default on the hosted demo would let anyone forge a session.
- **Every login attempt counts toward the limit,** not only failures. Alternative: failures only. Why: matches the spec's test ("a sixth attempt returns 429") and is simpler.
- **Logout works without a session** (204), and is exempt from the auth guard along with login. Alternative: 401. Why: logging out should never fail.
- **No CSRF token.** The cookie is `SameSite=Lax` and every state-changing endpoint takes a JSON body, which a cross-site form can't send without a preflight. Alternative: a double-submit token. Why: enough for a demo with no destructive Feature 4 endpoints; revisit when Feature 7/8 add actions.
- **The 401 code is `UNAUTHENTICATED`** for missing, invalid and expired cookies alike. The client knows whether it had a session, which is what the "Your session ended" copy needs.
- **Default sort tie-break: oldest first by the earliest active report's `received_at`,** then `id`. Alternative: the spec's `updated_at` desc. Why: R3 (binding) says priority tie-breaks use `received_at`, and Feature 6 breaks ties at 100 by age, oldest first; the list must show Feature 6's order. See *Spec issues* 3.
- **`location_source` for a multi-report incident** is the source of its most precise active report. Alternative: the most common source. Why: the centroid is pulled toward precise reports, so the most precise source best describes it.
- **`summary` comes from the most recent active report by `received_at`** (R3), not `created_at`.
- **Merged status stays accepted by the API filter** but the UI never sends it, as the design says.
- **The map's truncated notice uses `counts.total` from `/list`** ("The list has all 2,314") rather than a new field on `/map`.
- **Pin and cluster numbers are images, not map text,** and the style is fetched with a fallback (see architecture decisions).
- **`@turf/circle` is replaced by a small `circlePolygon()`.**
- **Refresh is a throttle with a trailing flush,** not a debounce.
- **Before Feature 7, a vanished selection shows "This incident is no longer in this view."** Alternative: building a stand-in `GET /incident`. Why: Feature 7 owns that endpoint and its merge-chain rules.
- **Replay is two empty slot components,** so Feature 9 adds behaviour without editing the header or menu layout.
- **The `/dispatch/*` route tree is lazy-loaded** so `/report` never downloads MapLibre.
- **`seed_load` is a new dev-only script** that refuses non-local databases, for the 2000-pin check and the stream demo.

## Spec issues found

1. **Hold idle time disagrees.** The spec's *Design Gate alignment* says `LIST_HOLD_IDLE_MS = 5000` ("in the last 5 s"); the approved design's follow-up A says 10 s, and the spec's own testing criteria say 10 s. The plan uses **10 000 ms** (the design wins). The spec line should be updated.
2. **The strict cursor can miss events.** `incident_events.created_at` defaults to `now()`, which is the transaction's *start* time. A placement transaction that starts before another but commits after it gets an older `created_at` than the cursor and is never read by `(created_at, id) > cursor`. The plan polls with a lookback (`STREAM_LOOKBACK_S = 5`) and drops already-seen event IDs. Alternative fix for the owners of the writers: use `clock_timestamp()` at insert, which narrows but doesn't remove the gap.
3. **Three different tie-break rules for the ranked order.** The live-map spec says priority desc then `updated_at` desc; Feature 6 says ties are broken by age, oldest first; contracts R3 says ordering and priority tie-breaks use `received_at`. The plan follows R3 and Feature 6 (oldest first by earliest active `received_at`). Feature 6 and this spec should state the same rule.
4. **"Bands are shown in the frontend only" contradicts the API.** `/list` returns `priority_band` and `counts.high/medium/low`, so the backend must know the boundaries. The plan defines them on both sides with one shared boundary table in both test suites. Changing a boundary means changing two constants.
5. **`incidents.version` already exists.** Feature 1 created it (default 1), but the spec's *Dependencies* says Feature 7 adds it and Feature 4 should return `version: 0` until then. The plan returns the real column. Feature 7's plan shouldn't add it again.
6. **"Debounce" is the wrong word.** `REFRESH_DEBOUNCE_MS` describes "at most once per second", which is a throttle. A literal debounce would never refresh during a continuous storm. Renamed to `REFRESH_INTERVAL_MS`.
7. **The spec's frontend file table predates the codebase:** it names `frontend/src/api/client.ts`, but the shared client is `frontend/src/lib/api.ts` (Feature 1, now owned by Feature 2). The plan keeps feature API modules in `src/api/` on top of `src/lib/api.ts`.
8. **`location_source` for an incident isn't defined** when its reports have different sources. The plan picks the most precise active report's source (decision above).
9. **Feature 3's `NoopPriorityManager` sets `priority = 0`, and Feature 3's planner confirmed it (unclassified incidents too).** Until Feature 6, every incident then shows "0 · Low" instead of "Not ranked yet"; edge case 6, the dotted pin, `counts.not_ranked` and `include_unranked` never show up in the week-1 demo; and a real 0 can't be told apart from "not calculated". `incidents.priority` is nullable and the live-map spec's edge case 6 assumes null. **Recommendation:** the no-op leaves `priority` `NULL` and `priority_reasons = []`. Unresolved between the two plans; the team lead or user should decide. This plan works either way: it treats `NULL` as not ranked and 0 as a real Low score.
10. **Feature 3's spec doesn't say where the paused state lives. Resolved between the plans:** Feature 3's migration 0006 adds `system_flags`; the worker upserts `extraction_pause`; `ExtractionPauseRepository(session).current()` returns a self-expiring `ExtractionPause` with a reason code (`daily_budget` | `rate_limit`). The extraction spec and contracts R7 should record this, and record that `reason` is a **code**, not display text (the client maps it to copy). Still open on Feature 3's side: its spec falls back to Ollama when the Gemini budget runs out, so it should say whether `daily_budget` is set only when jobs are actually postponed (no fallback reachable). Otherwise the banner says "paused" while Ollama keeps processing.
11. **`/map` without a `total`.** The design's truncated notice quotes the full count; the plan reuses `counts.total` from `/list`. Not a conflict, but the spec could say so.
12. **The spec calls the queue panel and `/` shortcut nice-to-haves but the design lists filters in the URL as plain behaviour.** The plan treats URL filters as required (edge case 4 depends on them) and keeps the shortcut and panel deferrable.

## Risks

- **SSE through Vite's dev proxy.** `http-proxy` usually passes `text/event-stream` through unbuffered, but compression or a proxy timeout can stall it. If M3 shows delays, configure the `/api/v1/stream` proxy entry with `proxyTimeout: 0` and no compression, or point `EventSource` directly at port 8000 in dev (cookies are per host, so this needs care).
- **SSE on Render and Cloudflare.** Cloudflare Quick Tunnels close idle connections after about 100 s and Render's proxy can close long requests; the 15 s heartbeat and `retry: 3000` cover both, and every reconnect refetches. **Never add `GZipMiddleware`** without excluding `text/event-stream`; it buffers the stream. It's unclear whether an open stream keeps a free Render instance awake; assume not.
- **Graceful shutdown with open streams.** Uvicorn waits for open responses on shutdown and `--reload`; endless generators can stall restarts. The hub's `aclose()` in the lifespan, generators checking `request.is_disconnected()`, and `--timeout-graceful-shutdown 5` keep restarts quick.
- **Client IP behind proxies.** Behind Render and Cloudflare, `request.client.host` is the proxy unless uvicorn runs with `--proxy-headers --forwarded-allow-ips='*'`; otherwise every dispatcher shares one rate-limit bucket. That flag belongs in the Ship feature's start command; `X-Forwarded-For` is spoofable, which is acceptable for a demo limiter.
- **One hub per process.** With several uvicorn workers each runs its own poller (correct, but N× queries). Keep one worker on Render.
- **OpenFreeMap has no uptime guarantee.** Handled by the style fallback and image-drawn numbers (M6). Its style URL may change; keep it in one constant.
- **Live paging with infinite queries.** Offset pages can shift between refetches during a storm, so a row may appear on two pages or be skipped until the next refresh. Flattening dedupes by id; the summary counts stay exact. Acceptable for a demo; keyset paging is the fix if it shows.
- **jsdom gaps:** no WebGL (hence the adapter), no layout (`offsetTop` stubbed in task 42), patchy `<dialog>` support (`Sheet` avoids `showModal` or the test setup polyfills it).
- **Week-1 load.** This is the largest week-1 feature; the W1 slice alone is about 20+ hours. The checkpoint fallback (stream-only demo) keeps week 1 honest if Feature 3 slips.
- **Feature 2's foundations arriving late** block every frontend task from 27 on. The pure modules (28, 31–34) and the whole backend track can proceed meanwhile.

---

## What I need from other features

### From Feature 2 (report intake)
- The foundations listed under *Depends on Feature 2*: router with `/report` and `/dispatch/*`, `tokens.css` with **every** token in `tokens.md` (priority, map, sizing and motion included), Public Sans, `lucide-react`, button variants, status line, error summary, footer, and `src/lib/api.ts` with `credentials: 'same-origin'`.
- **Lazy-load the `/dispatch/*` element** (or leave a placeholder this plan replaces with `React.lazy`).
- `GET /api/v1/config` returning `town_name`, `town_bbox` and `town_center` (the header title and the map's initial fit use it).
- A `RateLimiter` helper with an injectable clock, if intake builds one first (else task 3's `app/security/rate_limit.py` is shared).
- The list of public endpoints Feature 2 adds, for task 16's allowlist (`/config`, `/reports`, `/intake/check`, the status-polling endpoint, `/media/*`).
- Tell me if Feature 2 builds a dialog, popover or menu primitive, so I don't build a second one.

### From Feature 3 (extraction)
- `StandaloneMergeManager` writing a `create` event per new incident (the stream's only trigger until Feature 5) and filling `centroid`, `radius_m`, `damage_type`, `report_count`.
- **`NoopPriorityManager` leaving `priority` `NULL`**, not 0 (*Spec issues* 9; Feature 3 currently plans 0, so this needs a decision).
- `raw_output` always containing `summary` and `people_in_danger` on succeeded extractions.
- **Agreed:** migration 0006 `system_flags` and `ExtractionPauseRepository(session).current() -> ExtractionPause(paused, reason: ExtractionPauseReason | None, resumes_at: datetime | None)`, self-expiring once `resumes_at` passes (task 18b wraps it). Still needed: `extraction_pause` set only when jobs are really postponed (not while Ollama is processing), and `resumes_at` set for `daily_budget` (next 00:00 UTC) so the banner can show a time.

### From Feature 6 (priority)
- `priority_reasons` written as `[{code, label, points}]`, sorted highest first, with labels written for display (the card shows them verbatim).
- A `PriorityScale` implementation exposing `max_score` from `rules.yaml`, swapped in `deps.py`.
- Confirmation that the band boundaries (70 and 40) stay presentation-only, or new values for both constant tables.
- The tie-break rule written in one place that matches R3 (*Spec issues* 3).
