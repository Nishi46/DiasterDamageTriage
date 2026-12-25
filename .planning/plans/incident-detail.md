# Plan: incident-detail

> **D14 (2026-12-24): cut from this plan** — the 1 s changed-section highlight, the separate "photo didn't load" state (a load failure shows "Photo unavailable"), the 320 px toolbar wrap, and mobile "Show all" for history (mobile shows every event). Everything else stands.

**Spec**: .planning/specs/incident-detail.md
**Design**: .planning/design/screens/incident-detail.md (approved; its "Spec and contract changes" bind)
**Epic**: disaster-damage-triage (Feature 7)
**Created**: 2026-12-24
**Status**: draft
**Mode**: full-stack (backend first, then the page)
**Week**: 4 (D13), built before Feature 8

---

## Reconciled with the code and contracts

The contracts (R1, R2, R4, R13, D6, D12, D13) and the approved design win over the spec. Every departure from the spec:

1. **Split and undo already exist.** `SpatialMergeManager.split` and `.undo` (`backend/app/managers/merge_manager.py`) implement spec rules 7–9 with the R1 locks and the `expected_version` check, and `tests/merge/test_split.py` and `test_undo.py` cover them. This plan adds only a transaction owner, the endpoints and the page. It changes nothing in the merge manager.
2. **Error codes (R13):** an emptying split is `SPLIT_WOULD_EMPTY_INCIDENT` (400), not `CANNOT_SPLIT_ALL`. Undo with nothing left fails with `NOTHING_TO_UNDO` (409) and writes nothing; the spec's edge case 5 (an empty undo event) is dropped. `can_undo` in the detail is false in that case, so the button never offers an undo that would fail.
3. **`incidents.version` and `closed_reason` already exist** (migration 0003, version starting at 1; R8, R13). No column is added. **Migration 0008 adds only the CHECK the spec asked for** (`closed_reason` set exactly when `status = 'closed'`, and one of the four values), which 0003 left out.
4. **`status_change` and the `work_order_*` kinds are already in the CHECK and in `EventKind`.** Nothing to add.
5. **Validation failures are 422 `VALIDATION_ERROR`** (contracts' API conventions), not 400: a malformed ID, empty `report_ids`, an unknown close reason, a note over 500 characters.
6. **All 409s show the conflict banner.** `VERSION_CONFLICT`, `INCIDENT_CLOSED`, `INCIDENT_NOT_OPEN`, `ALREADY_UNDONE`, `NOTHING_TO_UNDO` and `INVALID_STATUS_TRANSITION` all mean "the page is out of date", so the client treats them the same way (design: "after a 409 from any action").
7. **Photos:** the endpoint reads bytes with `MediaStore.get(key)` (contracts R9 renamed `PhotoStore`) and returns them. There are no signed URLs here. The same endpoint works for the Supabase store once Feature 11 adds `get`. **The public `/media` mount in `app/main.py` is removed**, because it serves every photo without a session and the spec says photos stay private (task 17).
8. **Detail payload additions** (design changes 4–6, plus what the cards need):
   - `merge_evidence.matched_report_id`, and `matched_report_submitted_at` so the card can say "the report sent at 14:02 (no longer here)";
   - `merge_evidence.absorbed_incident_id` for "Joined when incident 77d… was merged in";
   - `updated_at`: the incident row's `updated_at`, the same field the list and preview card already show;
   - `priority_band` and `priority_capped` (as in the list payload), and `location_source` (the most precise member's source, as in the list);
   - `extraction.low_confidence` and the top-level `min_confidence` for the D9 line "Too unsure to classify (below 40%)";
   - `extraction.status` gains `failed` (the job finished without a succeeded extraction, the same rule as `derive_report_status`);
   - history rows carry `actor_name` lifted from the evidence.
9. **Dropped from the payload:** `transcript` (voice notes were cut in D12; there is no transcripts table) and `report_number` (the client numbers reports by position; design change 3).
10. **`work_order`** is always null until Feature 8, and its shape is the one agreed with `plan-workorder` (below), not the spec's `{id, status, is_stale}`.
11. **Cut (D6, R2, D13, design change 8):** "Move to incident…", undoing an undo, listing or removing merge blocks, the map snippet and the full-screen photo viewer (the photo opens in a new tab). The spec's nice-to-have "Kept separate from" list is cut with them.
12. **Close reasons are radio buttons** (design change 7). Values unchanged.
13. **File locations follow the repo:** API functions go in the existing `frontend/src/api/incidents.ts` (not a new `incident.ts`); the page's components go in `frontend/src/components/incidentDetail/` (the existing `components/incidents/` holds the list and map pieces).
14. **Live-map task 58** (the preview card's **Open incident** link and the merged-away card) is built here, as the live-map plan says ("built with Feature 7").
15. **The design's five new tokens** (`--media-report`, `--dialog-max`, `--page-max`, `--motion-slide`, `--motion-scale-from`) are already in `tokens.md` but not in `tokens.css`, so `styles/tokens.test.ts` fails until frontend task 1 adds them.

---

## Agreed with Feature 8 (`plan-workorder`)

> Agreed with `plan-workorder` and settled by the lead on 2026-12-24.

- **Migrations:** Feature 7 takes **0008** (the `closed_reason` check). Feature 8 takes **0009** (`work_orders`).
- **`work_order` in the detail payload** (null until Feature 8):
  ```json
  { "id": "w1…", "status": "draft", "is_stale": false, "stale_reason": null,
    "drafted_at": "…Z", "decided_by": null, "decided_at": null,
    "rejection_reason": null, "description_source": "llm", "can_draft": true }
  ```
  `status` is `draft | approved | rejected`; `description_source` is `llm | template` (Feature 8's CHECK). `can_draft` is true when the incident is open, has no active draft, and has no approved order whose `incident_version` equals the current version (Feature 8 computes it and `is_stale` in its reader). When an incident has several orders, the detail shows the newest (by `created_at`, then `id` DESC).
- **Backend seam:** Feature 7 defines the dataclass `WorkOrderSummary` in `app/domain/incident_detail.py` and the protocol `WorkOrderSummaryReader` (`summary_for(incident_id) -> WorkOrderSummary | None`, built per request with the session) in `app/managers/incident_detail_manager.py`. `app/api/deps.py` wires `NoWorkOrders` (always None); Feature 8 swaps in its repository there. The response model `WorkOrderSummaryResponse` lives in `app/api/schemas/incident_detail.py`.
- **Versions:** close and reopen bump `incidents.version`; work-order events never do (Feature 8 tests that). Split bumps only the source (the new incident starts at 1); undo bumps the source and, when it restores one, the absorbed incident.
- **Frontend seam:** `WorkOrderSummary` type in `types/incident.ts`. The page mounts `components/incidentDetail/WorkOrderSlotMount.tsx` at the top of the right column (after the reports in one column). It renders nothing until Feature 8 points it at `components/workOrder/WorkOrderSlot.tsx`. Props: `incident: IncidentDetail` and `primaryDemoted: boolean` (true while the split toolbar shows, so the slot's main button drops to secondary).
- **Shared UI:** Feature 7 builds `components/ui/Dialog.tsx`, `components/ui/Toast.tsx` and the dispatcher 911 banner `components/dispatch/EmergencyNotice.tsx`; Feature 8 reuses all three, plus the existing `components/ui/StatusLine.tsx` for banners. Skeletons and the not-found state are page-local, not shared. Feature 7 adds the five tokens to `tokens.css`.
- **Stream:** `useIncidentStream` is mounted per page (there is no shared dispatch layout). Task 30 adds its `onChange(ids | 'all')` option; the work order page calls it and invalidates `['workOrder', id]` when its incident changes.
- **Query keys:** detail `['incident', id]`. Feature 8 invalidates it after its actions.

---

## Interfaces

### Endpoints (all need the dispatcher cookie; errors use the contract's shape)

| Method and path | Request | 200 | Errors |
|---|---|---|---|
| `GET /api/v1/incident?id=` | query `id` (UUID) | `IncidentDetailResponse` | 404 `INCIDENT_NOT_FOUND`; 422; 500 `MERGE_CHAIN_INVALID` (logged) |
| `POST /api/v1/incident/split` | `{incident_id, report_ids (1–200), expected_version}` | `{source, created, merge_blocks_created}`; each side `{id, version, report_count, priority}` | 409 `VERSION_CONFLICT` (details `current is N`), `INCIDENT_CLOSED`, `INCIDENT_NOT_OPEN`; 400 `SPLIT_WOULD_EMPTY_INCIDENT`, `REPORT_NOT_IN_INCIDENT`; 404; 422 |
| `POST /api/v1/incident/undo-merge` | `{incident_id, event_id, expected_version}` | `{source, target (+restored), report_ids_moved, report_ids_skipped, merge_blocks_created}` | 409 `VERSION_CONFLICT`, `INCIDENT_CLOSED`, `INCIDENT_NOT_OPEN`, `ALREADY_UNDONE`, `NOTHING_TO_UNDO`; 400 `EVENT_NOT_UNDOABLE`, `SPLIT_WOULD_EMPTY_INCIDENT`; 404 `EVENT_NOT_FOUND`, `INCIDENT_NOT_FOUND`; 422 |
| `POST /api/v1/incident/close` | `{incident_id, expected_version, reason, note?}` | `{id, status, closed_reason, version}` | 409 `VERSION_CONFLICT`, `INVALID_STATUS_TRANSITION`; 404; 422 |
| `POST /api/v1/incident/reopen` | `{incident_id, expected_version}` | same | same |
| `GET /api/v1/report/photo?report_id=` | query | `image/jpeg`, `Cache-Control: private, max-age=3600`, `X-Content-Type-Options: nosniff` | 404 `PHOTO_NOT_FOUND` (no report, deleted report, no photo, or missing file); 422 |

Request bodies forbid unknown keys (`extra="forbid"`, as in `app/api/schemas/incidents.py`). `actor_name` always comes from the session's `display_name`, never from the body.

### Detail response (snake_case on the wire)

```json
{
  "id": "6f1…", "redirected_from": null, "status": "open", "closed_reason": null, "version": 4,
  "damage_type": "fallen_tree", "priority": 82, "priority_band": "high", "priority_capped": false,
  "priority_reasons": [{ "code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 30 }],
  "centroid": { "lat": 37.66, "lon": -121.87 }, "radius_m": 35.0, "location_source": "gps",
  "people_in_danger": false, "min_confidence": 0.4, "updated_at": "…Z",
  "reports": [{
    "id": "a11…", "source": "resident", "text": "Huge tree down…", "photo_url": "/api/v1/report/photo?report_id=a11…",
    "location": { "lat": 37.66, "lon": -121.87 }, "location_accuracy_m": 12.0, "location_source": "gps",
    "submitted_at": "…Z", "received_at": "…Z",
    "extraction": { "status": "succeeded", "model": "gemini-3.5-flash-lite", "damage_type": "fallen_tree",
      "severity": "high", "hazards": { "road_blocked": true, "live_wire": false, "structure_hit": false,
      "vehicle_involved": false, "water_depth": "none" }, "summary": "…", "people_in_danger": false,
      "confidence": 0.86, "low_confidence": false },
    "joined_by_event_id": "e01…",
    "merge_evidence": null
  }],
  "history": [{ "id": "e05…", "kind": "merge", "actor": "system", "actor_name": null, "created_at": "…Z",
    "evidence": { "report_ids": ["b22…"], "matched_report_id": "a11…", "distance_m": 34, "similarity": 0.91, "time_gap_s": 420 },
    "can_undo": true, "undone_by_event_id": null }],
  "work_order": null
}
```
- `reports`: active members whose report isn't soft-deleted, oldest first by `received_at`, then `id` (R3). Locations only from `report_effective_locations` (R4).
- `extraction`: the current one (newest succeeded, R13 order); `{status: "failed"}` when the extraction job is `failed` or `done` with no succeeded row; otherwise `{status: "pending"}`.
- `merge_evidence`: built from the event that added the report (`joined_by_event_id`) when that event is a `merge` on this incident: `{matched_report_id, matched_report_submitted_at, distance_m, similarity, time_gap_s, absorbed_incident_id}`, with missing keys null. Null for reports added by `create` or `undo` events; the client reads those events from `history` ("First report", "Moved here from incident 6f1…", "Came back when the merge was undone").
- `history`: every event on this incident, newest first (`created_at`, then `id` DESC), with `undone_by_event_id` (the event whose `reverses_event_id` points at it).
- **`can_undo`** is true only when all hold: the event is a `merge` on this incident and not the absorbed-side half; nothing reverses it; the incident is `open`; at least one active report has `joined_by_event_id` equal to it; and at least one active report doesn't. This mirrors the manager's own checks (`_undoable`, `ALREADY_UNDONE`, `NOTHING_TO_UNDO`, `SPLIT_WOULD_EMPTY_INCIDENT`), so a shown button can only fail through a race.
- `people_in_danger`: any active report's current extraction says so, low confidence included (R13 leans safe).

### Backend components

```
routers/incident.py ──► IncidentDetailManager ──► IncidentDetailRepository (reads)
        │                     │                    WorkOrderSummaryReader (NoWorkOrders until F8)
        │                     └─ app/domain/incident_detail.py (pure: chain, evidence, can_undo, build)
        └────────────► IncidentActionManager ──► SpatialMergeManager.split / .undo (R1, unchanged)
                              │                   IncidentRepository (close/reopen: row lock, set_status, event, bump)
                              │                   DefaultPriorityManager (reopen rescores)
                              └─ owns the transaction: commit on success, rollback on ApiError
routers/report_photo.py ─► ReportPhotoManager ──► ReportRepository.photo_key + MediaStore.get
```

- **`IncidentActionManager`** is the only new code that commits. Split and undo: call the merge manager with `actor=Actor.DISPATCHER`, `actor_name`, `expected_version`; commit; read `IncidentRepository.summaries([source, other])` for the response. **Close and reopen** (R1 step 2 only, no type lock): `lock_incidents([id])` → 404 if missing → `expected_version` check (409 `VERSION_CONFLICT`, details `current is N`) → status check (409 `INVALID_STATUS_TRANSITION` for closing a closed or merged incident, or reopening an open or merged one) → `set_status` → a `status_change` event with `{from, to, reason, note, actor_name}` → `bump_versions([id])` → on reopen, `priority.recalculate(session, [id])` (rules may have changed while it was closed; `rescore` skips non-open incidents) → commit. Version is checked **before** status here, so a stale page always gets the conflict banner; split and undo keep the merge manager's existing order.
- **`IncidentDetailManager.get(id)`:** follow the chain (`follow_merge_chain`, at most 10 steps, a loop or an 11th step → `ApiError(MERGE_CHAIN_INVALID, 500)` plus `logger.error` with the IDs); 404 when the start or any step is missing or soft-deleted; read reports and events; look up `submitted_at` for matched reports that are no longer members; build the result with the pure builder; add the band and capped flag from `PriorityScale`; add the work order from the reader.
- **Stream:** no change. The hub already emits `incident.updated` for every new `incident_events` row of any kind, so split (two incidents), undo (two), close and reopen reach other dispatchers. Task 16 proves it.

### Frontend components (`frontend/src/`)

| File | Role |
|---|---|
| `routes/dispatch/IncidentPage.tsx` | Route `/dispatch/incident?id=`; header (reuses `DispatchHeader`, `ConnectionIndicator`, `QueueBadge`, `PausedBanner`), banners, two columns from `--bp-wide`, toasts, dialogs |
| `hooks/useIncidentDetail.ts` | Query `['incident', id]`; `held` (selection or dialog open) turns off window-focus refetch and polling; stream changes while held are checked by version (below) |
| `hooks/useIncidentActions.ts` | The four mutations; on success a toast and a refetch; on any 409 the conflict state; on 400 the dialog's error summary |
| `hooks/useSignOut.ts` | Sign-out moved out of `DispatchPage` so both pages share it |
| `lib/evidence.ts` | `formatEvidence`, `joinedBecause`, `historySentence`, `shortId` (3 characters + "…") |
| `lib/detailChanges.ts` | `changedSections(prev, next)` for the 1 s highlight; `reconcileSelection(selected, next)` after Reload |
| `components/dispatch/EmergencyNotice.tsx` | The dispatcher 911 banner, shared with Feature 8 |
| `components/incidentDetail/` | `PageBanners`, `IncidentTitle`, `ReportCard`, `ReportPhoto`, `ReportList` (with the selection toolbar), `IncidentHistory`, `ActionDialogs` (split, undo), `CloseDialog` (close, reopen), `WorkOrderSlotMount` |
| `components/incidents/PriorityReasons.tsx` | The preview card's private `Reasons`, extracted and shared |
| `components/ui/Dialog.tsx`, `components/ui/Toast.tsx` | Shared with Feature 8 |

**Live updates while the dispatcher is working.** `useIncidentStream` gains an `onChange(ids | 'all')` option (`'all'` after a reconnect). When this incident changes:
- nothing selected and no dialog open → refetch quietly and highlight the sections whose content changed;
- otherwise fetch a fresh copy outside the cache and compare `version`: the same version (a priority rescore, or a work order event) → write it to the cache, which can't invalidate the selection; a different version → show the conflict banner and keep the stale data until **Reload**. This also stops the stream's echo of the dispatcher's own action from raising a false conflict.

**Redirect:** when `redirectedFrom` is set, seed `['incident', survivorId]` with the response, then `navigate(…?id=survivor, {replace: true, state: {redirectedFrom}})`, and show the redirected banner from `location.state`.

**Photo errors:** an `<img>` error can't tell a 404 from a network failure, so on `onError` the card makes one `fetch` of the same URL: 404 → "Photo unavailable"; anything else → "Photo didn't load" with **Try again** (which re-renders the image with a cache-busting key).

---

## Files to add

**Backend** (`backend/`)
- `migrations/versions/0008_incident_closed_reason_check.py`
- `app/domain/incident_detail.py`
- `app/repositories/incident_detail_repository.py`
- `app/managers/incident_detail_manager.py`, `app/managers/incident_action_manager.py`, `app/managers/report_photo_manager.py`
- `app/api/schemas/incident_detail.py`
- `app/api/routers/incident.py`, `app/api/routers/report_photo.py`
- tests: `test_incident_detail_domain.py`, `test_merge_chain.py`, `test_incident_detail_repository.py`, `test_incident_repository_status.py`, `test_incident_detail_manager.py`, `test_incident_action_manager.py`, `test_incident_close_reopen.py`, `test_report_photo_manager.py`, `test_incident_action_concurrency.py`, `test_incident_detail_schemas.py`, `test_incident_deps.py`, `test_incident_api.py`, `test_report_photo_api.py`, `test_incident_api_csrf.py`, `test_incident_stream_events.py`

**Frontend** (`frontend/src/`)
- `routes/dispatch/IncidentPage.tsx`, `.module.css`, `.test.tsx`, `IncidentPage.flows.test.tsx`
- `hooks/useIncidentDetail.ts`, `useIncidentActions.ts`, `useSignOut.ts` and their tests
- `lib/evidence.ts`, `lib/detailChanges.ts` and tests
- `components/ui/Dialog.tsx`, `Toast.tsx` (+ CSS modules, tests)
- `components/incidents/PriorityReasons.tsx` (+ CSS module, test)
- `components/incidentDetail/*` (each with a CSS module and a test)
- `test/incidentDetailFixtures.ts`

## Files to change

- `backend/app/models/incidents.py` (mirror the 0008 check), `app/domain/enums.py` (`ClosedReason`), `app/domain/error_codes.py` (`INVALID_STATUS_TRANSITION`, `PHOTO_NOT_FOUND`, `MERGE_CHAIN_INVALID`), `app/repositories/incident_repository.py` (`set_status`, `summaries`), `app/repositories/report_repository.py` (`photo_key`), `app/api/deps.py`, `app/main.py` (two routers in, `/media` mount out), `tests/test_dispatcher_auth_guard.py`, `tests/test_media_mount.py`, `tests/test_schema_incidents.py`, `CLAUDE.md`, and a reconciliation note at the end of `.planning/specs/incident-detail.md`.
- `frontend/src/styles/tokens.css`, `types/incident.ts`, `api/incidents.ts`, `routes/dispatch/queryClient.ts` (a `MutationCache` 401 re-checks the session), `hooks/useIncidentStream.ts`, `lib/geo.ts` (`distanceM`), `routes/dispatch/DispatchPage.tsx` (uses `useSignOut`), `routes/dispatch/DispatchRoutes.tsx` (the `incident` route), `components/incidents/IncidentPreview.tsx` (shared reasons; task 58).

---

## Tasks

Test first in every task, one commit each, at most 3 files. Backend paths are relative to `backend/`, frontend paths to `frontend/src/`.

### Phase 1: backend schema, types and pure logic

| # | Task | Files | Test |
|---|---|---|---|
| 1 | Migration 0008: backfill `closed_reason = 'resolved'` where `status = 'closed'` and it's NULL, then `ck_incidents_closed_reason` (`(status = 'closed') = (closed_reason IS NOT NULL)`) and `ck_incidents_closed_reason_value` (NULL or one of the four); the model mirrors both | `migrations/versions/0008_incident_closed_reason_check.py`, `app/models/incidents.py`, `tests/test_schema_incidents.py` | Closed without a reason, open with a reason and an unknown reason each raise `IntegrityError`; `merged` with NULL is fine; downgrade drops both; `test_model_drift.py` and `test_migration_imports.py` pass (the value list is copied, not imported) |
| 2 | `ClosedReason` StrEnum (`resolved`, `duplicate`, `not_actionable`, `invalid`); error codes `INVALID_STATUS_TRANSITION`, `PHOTO_NOT_FOUND`, `MERGE_CHAIN_INVALID` | `app/domain/enums.py`, `app/domain/error_codes.py`, `tests/test_enums.py` | `ClosedReason` added to `SPEC_VALUES` with the four values (task 1's schema test checks the CHECK rejects anything else) |
| 3 | Pure detail types and builder: `DetailReportRow`, `DetailEventRow`, `ExtractionView`, `MergeEvidence`, `WorkOrderSummary`, `IncidentDetail`; `extraction_view(row, min_confidence)`, `merge_evidence_for(report, events_by_id, matched_times)`, `can_undo(event, incident_id, status, reports)`, `people_in_danger(reports)`, `location_source(reports, centroid)`, `build_detail(...)` | `app/domain/incident_detail.py`, `tests/test_incident_detail_domain.py` | Table tests: join evidence copied with the matched time; absorb evidence → only `absorbed_incident_id`; `create`/`undo` joins → None; `can_undo` false for each failing condition (not a merge, absorbed half, undone, closed, none of its reports left, all reports from it) and true otherwise; failed vs pending (job `failed`, job `done`, job `processing`, no job); confidence 0.39 vs 0.40 for `low_confidence`; a low-confidence report with `people_in_danger` sets the flag; `test_layer_imports.py` passes |
| 4 | `follow_merge_chain(start_id, lookup, max_steps=10)` with `lookup(id) -> (status, merged_into_id) | None`; returns `(survivor_id, redirected_from)` or raises `MergeChainInvalid` / `LookupError` | `app/domain/incident_detail.py`, `tests/test_merge_chain.py` | Open → itself, `redirected_from` None; A→B→C → C with `redirected_from = A`; a loop A→B→A and an 11-step chain → `MergeChainInvalid`; a missing hop → `LookupError`; a closed survivor is returned (closed isn't merged) |

### Phase 2: backend repositories (real Postgres)

| # | Task | Files | Test |
|---|---|---|---|
| 5 | `IncidentDetailRepository`: `incident(id)` (header row with `merged_into_id`, `deleted_at IS NULL`), `chain_step(id)` for task 4's lookup, `reports(id)` (active links, undeleted reports, the view's location, the current extraction as a lateral with `CURRENT_EXTRACTION_ORDER`, the `extract_report` job's status by `dedupe_key`, `added_by_event_id`), `events(id)` (newest first, with `undone_by_event_id` from a self-join on `reverses_event_id`), `submitted_times(report_ids)` | `app/repositories/incident_detail_repository.py`, `tests/test_incident_detail_repository.py` | A soft-deleted link and a soft-deleted report are left out; the location comes from the view; an older succeeded and a newer failed extraction → the succeeded one; two succeeded rows with the same `created_at` → the higher `id`; job status read; reports oldest first by `received_at` even when `created_at` disagrees; events newest first and `undone_by_event_id` set after `SpatialMergeManager.undo` |
| 6 | `IncidentRepository.set_status(id, status, closed_reason)` and `summaries(ids) -> list[IncidentSummary(id, version, report_count, priority)]` | `app/repositories/incident_repository.py`, `tests/test_incident_repository_status.py` | Close sets the reason and passes the 0008 check; reopen clears it; `summaries` returns rows in ID order and skips soft-deleted ones |
| 7 | `ReportRepository.photo_key(report_id) -> str | None` (None for a missing, soft-deleted or photo-less report) | `app/repositories/report_repository.py`, `tests/test_report_repository.py` | The three None cases and the found case |

### Phase 3: backend managers

| # | Task | Files | Test |
|---|---|---|---|
| 8 | `IncidentDetailManager.get(id)` with `WorkOrderSummaryReader` and `NoWorkOrders`; `MERGE_CHAIN_INVALID` logs the chain | `app/managers/incident_detail_manager.py`, `tests/test_incident_detail_manager.py` | Built with factories and the real merge manager: reports oldest first with evidence; history newest first; a merged incident resolves with `redirected_from`; unknown and soft-deleted → 404; a hand-made loop → 500 and one `caplog` error record; band and capped come from the scale; `work_order` is None; a fake reader's summary is passed through |
| 9 | `IncidentActionManager.split` and `.undo`: delegate, commit, read summaries; an `ApiError` rolls back | `app/managers/incident_action_manager.py`, `tests/test_incident_action_manager.py` | Split 1 of 3 → committed (a second session sees it), `source.version` +1, `created.version == 1`, counts right; undo of a join and of an absorb (`target.restored`, the absorbed incident's version +1); a stale version → 409 and the row counts of `incidents`, `incident_reports`, `incident_events` and `merge_blocks` unchanged; evidence holds the session's `actor_name` and `actor = dispatcher` |
| 10 | `IncidentActionManager.close` and `.reopen` | `app/managers/incident_action_manager.py`, `tests/test_incident_close_reopen.py` | open → closed → open with two `status_change` events whose evidence is `{from, to, reason, note, actor_name}`, versions +1 each, `closed_reason` set then cleared; closing a closed one, reopening an open one, and either on a merged one → `INVALID_STATUS_TRANSITION`; a stale version → `VERSION_CONFLICT` even when the status is also wrong; reopen calls priority with `[id]` (spy) and close doesn't; no advisory lock in `pg_locks` during close (R1 step 2 only); after close, `place` of a nearby report makes a new incident |
| 11 | `ReportPhotoManager.photo(report_id) -> bytes` | `app/managers/report_photo_manager.py`, `tests/test_report_photo_manager.py` | With `LocalMediaStore` on `tmp_path`: found → bytes; no report, deleted report, no photo, and a key whose file is gone → `PHOTO_NOT_FOUND` 404 |
| 12 | Concurrency through the action manager (real threads, own sessions, `Barrier`, modelled on `tests/merge/test_merge_concurrency.py`) | `tests/test_incident_action_concurrency.py` | Two splits with the same `expected_version` → exactly one succeeds, the other is 409 `VERSION_CONFLICT` (parametrized 10); dispatcher split vs worker `place` on the same incident, 50 repeats, a 10 s join timeout, no deadlock and `report_count` equals active links; close vs split with the same version → exactly one succeeds |

### Phase 4: backend API

| # | Task | Files | Test |
|---|---|---|---|
| 13 | Schemas: `IncidentDetailResponse.from_detail`, `WorkOrderSummaryResponse`, `SplitRequest` (`report_ids` 1–200, deduplicated), `UndoMergeRequest`, `CloseRequest` (`reason: ClosedReason`, `note` stripped, empty → None, max 500), `ReopenRequest`, and the action responses | `app/api/schemas/incident_detail.py`, `tests/test_incident_detail_schemas.py` | Unknown keys, empty `report_ids`, 201 IDs, a bad reason and a 501-character note are rejected; a detail round-trips to the documented JSON keys; datetimes end in `Z` |
| 14 | Wiring: `get_incident_detail_manager`, `get_incident_action_manager` (`SpatialMergeManager(settings, DefaultPriorityManager(app.state.priority_rules, settings.extraction_min_confidence))`), `get_report_photo_manager`, `NoWorkOrders` | `app/api/deps.py`, `tests/test_incident_deps.py` | Each factory builds its manager from test settings; the action manager's priority manager uses the rules `create_app` loaded |
| 15 | Router `incident.py` (prefix `/incident`, `require_dispatcher` on the router, `DispatcherDep` per action for `display_name`) and its registration | `app/api/routers/incident.py`, `app/main.py`, `tests/test_incident_api.py` | Through `TestClient` with a session cookie: GET happy path and redirect; each action's 200 body; one 409, 400, 404 and 422 per endpoint in the contract's error shape |
| 16 | Router `report_photo.py` and its registration | `app/api/routers/report_photo.py`, `app/main.py`, `tests/test_report_photo_api.py` | 200 with `image/jpeg`, the two headers and the bytes; 404 `PHOTO_NOT_FOUND`; 422 for a bad ID |
| 17 | Remove the public `/media` mount (`_mount_local_media`, `_MediaFiles`) | `app/main.py`, `tests/test_media_mount.py`, `app/media/local.py` (docstring) | `GET /media/reports/<id>/photo.jpg` is 404 even when the file exists; the photo endpoint is the only way to it |
| 18 | Guard and CSRF: add the five new routes to `KNOWN_GUARDED`; a `text/plain` body (what a cross-site form can send) to each POST is rejected and changes nothing | `tests/test_dispatcher_auth_guard.py`, `tests/test_incident_api_csrf.py` | The guard walk finds them all 401 without a cookie; `Content-Type: text/plain` → 422 and the row counts are unchanged |
| 19 | Stream picks up the new events | `tests/test_incident_stream_events.py` | A `StreamHub` with the real `IncidentEventFeed` on the test database (the fake feed in `tests/stream_helpers.py` can't see real writes), driven with `poll_once`: a split yields `incident.updated` for both incidents; undo for both; close and reopen for one |
| 20 | Docs: `CLAUDE.md` (the incident endpoints, `IncidentActionManager` as the only committer for dispatcher actions, photos only through the endpoint); the spec's reconciliation note listing this plan's departures | `CLAUDE.md`, `.planning/specs/incident-detail.md` | `make lint` passes |

### Phase 5: frontend foundations

| # | Task | Files | Test |
|---|---|---|---|
| 21 | The five design tokens | `styles/tokens.css` | `styles/tokens.test.ts` passes again (it fails now, see departure 15) |
| 22 | Types (`IncidentDetail`, `IncidentReport`, `Extraction`, `MergeEvidence`, `IncidentEvent`, `ClosedReason`, `WorkOrderSummary` with `canDraft`, the four requests and responses) and API functions `getIncident`, `splitIncident`, `undoMerge`, `closeIncident`, `reopenIncident` | `types/incident.ts`, `api/incidents.ts`, `api/incidents.test.ts` | Each calls the right URL and method with snake_case keys; `getIncident` encodes the ID; an error body becomes `ApiError` with `code` |
| 23 | `useIncidentDetail(id)` and the mutation 401 rule | `hooks/useIncidentDetail.ts`, `hooks/useIncidentDetail.test.tsx`, `routes/dispatch/queryClient.ts` | Key `['incident', id]`; with `held` true there's no refetch on window focus or interval; `checkHeldChange()` writes a same-version copy to the cache and returns `conflict` for a new version; a 401 from a mutation invalidates the session |
| 24 | `lib/evidence.ts`: `formatEvidence` ("34 m apart · 91% similar · 7 min apart", missing values left out), `joinedBecause(report, reports, history)` (matched report by number, or "the report sent at 14:02 (no longer here)"; absorbed; first report; moved here from a split; came back from an undo), `historySentence(event)` for every kind, `shortId` | `lib/evidence.ts`, `lib/evidence.test.ts` | One case per design sentence, including "Closed by Sam — resolved: "Crew cleared it"" and "Reopened by Sam" |
| 25 | `distanceM(a, b)` (haversine) for "22 m from the incident centre" | `lib/geo.ts`, `lib/geo.test.ts` | Two points 40 m apart → 40 ± 0.5 |
| 26 | `lib/detailChanges.ts`: `changedSections(prev, next)` (title, reasons, reports, history, work order) and `reconcileSelection(selected, next)` returning kept IDs and the count dropped | `lib/detailChanges.ts`, `lib/detailChanges.test.ts` | A new history row only flags history; a moved report flags reports and is dropped from the selection with count 1 |
| 27 | `Dialog`: modal, `aria-modal`, `aria-labelledby`, focus on the title (`tabindex="-1"`), focus trapped, Esc closes, focus returns to the opener, full screen below `--bp-tablet`. jsdom 31 has no `showModal`, so this is a small focus trap with `inert` on the page behind it, not a native `<dialog>` | `components/ui/Dialog.tsx`, `.module.css`, `.test.tsx` | Tab cycles inside; Esc calls `onClose`; focus goes back to the button that opened it |
| 28 | `Toast` region: one `aria-live="polite"` region; toasts with a link stay until dismissed, others 6 s, paused on hover or focus | `components/ui/Toast.tsx`, `.module.css`, `.test.tsx` | Fake timers: a plain toast leaves after 6 s, not while hovered; a link toast stays |
| 29 | `useSignOut` moved out of `DispatchPage` | `hooks/useSignOut.ts`, `hooks/useSignOut.test.tsx`, `routes/dispatch/DispatchPage.tsx` | A failed logout still clears the session and navigates to login; `DispatchPage.test.tsx` stays green |
| 30 | `useIncidentStream({ onChange })`: called with the flushed IDs, and with `'all'` after a reconnect | `hooks/useIncidentStream.ts`, `hooks/useIncidentStream.test.tsx` | `fakeEventSource` events reach `onChange` once per debounce; a reconnect sends `'all'`; existing behaviour unchanged |

### Phase 6: frontend parts

| # | Task | Files | Test |
|---|---|---|---|
| 31 | `PriorityReasons` (the preview's block: right-aligned points, rule, total, "capped from", "0" not "+0", the not-ranked line) | `components/incidents/PriorityReasons.tsx`, `.module.css`, `.test.tsx` | Capped, informational 0-point reason, unranked |
| 32 | The preview card uses it; the private `Reasons` and its CSS go | `components/incidents/IncidentPreview.tsx`, `IncidentPreview.module.css` | `IncidentPreview.test.tsx` stays green |
| 33 | `EmergencyNotice` (the report form's banner pattern: `role="alert"` on first render only, **Call 911** `tel:911`, the "read by a model" line) | `components/dispatch/EmergencyNotice.tsx`, `.module.css`, `.test.tsx` | Alert role on mount, not re-added on re-render; the link is `tel:911` |
| 34 | `PageBanners`: conflict (`role="status"`, **Reload**, focus moved to it after a 409), redirected, closed (with **Reopen**), in the design's order | `components/incidentDetail/PageBanners.tsx`, `.module.css`, `.test.tsx` | Each banner's text; focus lands on Reload when asked |
| 35 | `IncidentTitle`: badge, `h1` type (or "Unclassified"), line 2 (status, count, accuracy and source, "updated 14:09"), **Close incident** / **Reopen** secondary | `components/incidentDetail/IncidentTitle.tsx`, `.module.css`, `.test.tsx` | Open and closed variants; the button's label switches |
| 36 | `ReportPhoto`: lazy 4:3 image, alt text "Photo from report 2, sent at 14:05: {summary}", opens in a new tab, the 404 vs failed classification and **Try again** | `components/incidentDetail/ReportPhoto.tsx`, `.module.css`, `.test.tsx` | Image error + fetch 404 → "Photo unavailable"; fetch 500 → "Photo didn't load" and Try again re-renders it |
| 37 | `ReportCard` (`article`, `h3` "Report N", header as the checkbox hit area with the summary in its label, "received" when more than a minute later, joined-because line, the undo link, words or "No words — photo only.", the Read-as line with hazards as words, every extraction state, emergency chip, distance from centre, closed and single-report variants) | `components/incidentDetail/ReportCard.tsx`, `.module.css`, `.test.tsx` | One test per card state in the design's table |
| 38 | `ReportList` with the selection toolbar ("2 of 3 reports selected", Clear, Split; disabled with the reason when all are selected; "One report — nothing to split."; the "moved and was unselected" line) | `components/incidentDetail/ReportList.tsx`, `.module.css`, `.test.tsx` | Select two → toolbar; select all → disabled with `aria-describedby`; closed → no checkboxes or helper text |
| 39 | `IncidentHistory` (`ol`, newest first, sentences from task 24, undo button named "Undo merge of 1 report from 14:09", "Undone" chip, links to other incidents, mobile accordion with 20 newest and **Show all N events**) | `components/incidentDetail/IncidentHistory.tsx`, `.module.css`, `.test.tsx` | Undoable, undone, absorbed and split rows; 43 events → 20 and Show all |
| 40 | `ActionDialogs`: split (lists the selected reports) and undo (moves out, already gone as a count, restored vs new incident copy); sending state; 400 message in an `ErrorSummary` | `components/incidentDetail/ActionDialogs.tsx`, `.test.tsx` | The copy for both undo variants; buttons disabled while sending; a 400 keeps the dialog open with the message |
| 41 | `CloseDialog` (radio reasons, note with "0 / 500" counter turning `--color-danger`, "Choose a reason" error summary with `aria-invalid`) and the reopen confirm | `components/incidentDetail/CloseDialog.tsx`, `.module.css`, `.test.tsx` | Submitting with no reason shows the summary linked to the group; 501 characters still submits and shows the server's 422 message |
| 42 | `useIncidentActions`: the four mutations, toasts ("Split 2 reports into a new incident" with **Open new incident**, "Restored incident 77d…", "Moved 1 report to a new incident", "1 report was already split off", "Incident closed", "Incident reopened"), any 409 → conflict, 400/422 → dialog error, then refetch and clear the selection | `hooks/useIncidentActions.ts`, `hooks/useIncidentActions.test.tsx` | Each outcome per action, with `fetch` stubbed |
| 43 | `WorkOrderSlotMount` (renders nothing; documents the Feature 8 props) and the `incident` route | `components/incidentDetail/WorkOrderSlotMount.tsx`, `routes/dispatch/DispatchRoutes.tsx`, `routes/dispatch/DispatchRoutes.test.tsx` | `/dispatch/incident?id=x` renders the page inside `RequireSession`; without a session it goes to login and back |

### Phase 7: the page

| # | Task | Files | Test |
|---|---|---|---|
| 44 | `IncidentPage`: header, **Back to map**, banners, title, reasons, reports, slot, history; two columns from `--bp-wide` with the sticky, focusable, labelled right column; loading skeletons with `aria-busy`; 404; error with Retry keeping data at `--opacity-locked`; closed with 0 reports; demo footer | `routes/dispatch/IncidentPage.tsx`, `.module.css`, `.test.tsx` | Each page state in the design's table, with `fetch` stubbed |
| 45 | Page flows: redirect (URL replaced, banner shown, cache seeded so there's one request); a 409 from split closes the dialog and shows the banner with the selection kept; Reload reconciles the selection; a stream change with nothing selected refetches and highlights; with a selection, a same-version change updates quietly and a new version shows the banner; the 911 notice when flagged | `routes/dispatch/IncidentPage.flows.test.tsx`, `test/incidentDetailFixtures.ts` | As listed |
| 46 | Live-map task 58: the preview card's **Open incident** link to `/dispatch/incident?id=`; when the selection vanishes, `getIncident` → "This incident was merged into another one." with **View the merged incident**, closed → "Closed", 404 keeps the fallback | `components/incidents/IncidentPreview.tsx`, `IncidentPreview.test.tsx` | The three outcomes; the old "no link yet" test is replaced |
| 47 | Browser check at 320, 375, 768 and 1440 px against a seeded database (split, undo, close, reopen, the conflict from a second tab), keyboard only, reduced motion | none (`make seed`, `npm run dev`; screenshots kept outside the repo) | Every row of the design's page-state and responsive tables seen once; `make lint` and `make test` green |

---

## Parallel or sequential

| Work | Can run in parallel with | Must wait for |
|---|---|---|
| 1, 2 | each other, and phase 5 | none |
| 3 → 4 | 5–7 | 2 (same domain file, so 3 then 4) |
| 5, 6, 7 | each other | 1 (6 needs the check) |
| 8 | 9–11 | 3, 4, 5 |
| 9 → 10 | 11 (same file, so 9 then 10) | 2, 6 |
| 11 | 8–10 | 7 |
| 12 | 13, 14 | 9, 10 |
| 13 | 8–12 | 3 |
| 14 → 15 → 16 → 17 | sequential (`deps.py`, then `main.py` three times) | 8–11, 13 |
| 18, 19 | each other | 15, 16 |
| 20 | anything | 15–19 |
| 21–30 | each other, and all of phases 1–4 (fixtures follow the documented JSON) | none; 23 after 22 |
| 31 → 32 | 33–41 | 21 |
| 33–41 | each other | 21, 22, 24 (and 25 for 37, 27 for 40–41) |
| 42 | 33–41 | 22, 23, 28 |
| 43 | 33–42 | 22 |
| 44 → 45 | sequential | 23, 26, 29, 30, 31, 33–43 |
| 46 | 44 | 22, 32 |
| 47 | none | everything, backend included |
| Feature 8 | after 3, 8, 14 (the seam) and 43–44 (the slot) | |

---

## Testing plan: spec edge cases → tests

| # | Edge case | Test |
|---|---|---|
| 1 | Two dispatchers split at once | `test_incident_action_concurrency.py::test_two_splits_same_version_one_wins[0..9]`; `IncidentPage.flows.test.tsx::conflict after split keeps the selection` |
| 2 | Worker merges while the dispatcher splits | `test_incident_action_concurrency.py::test_split_and_place_never_deadlock[0..49]`; existing `tests/merge/test_merge_concurrency.py::test_split_and_place_at_once_do_not_deadlock` |
| 3 | Link to a merged incident; loop or > 10 steps | `test_merge_chain.py::test_chain_resolves_to_survivor`, `::test_loop_is_invalid`, `::test_eleven_steps_is_invalid`; `test_incident_detail_manager.py::test_merged_incident_redirects`, `::test_chain_loop_is_500_and_logged`; `IncidentPage.flows.test.tsx::redirect replaces the url` |
| 4 | Undo an older merge after later merges | existing `tests/merge/test_undo.py::test_undo_old_merge_moves_only_its_reports`; `test_incident_detail_domain.py::test_can_undo_per_merge_event` |
| 5 | Undo when all its reports were split off (R13: `NOTHING_TO_UNDO`) | existing `test_undo.py::test_nothing_to_undo_changes_nothing`; `test_incident_detail_domain.py::test_can_undo_false_when_none_of_its_reports_remain`; `test_incident_api.py::test_undo_nothing_left_is_409` |
| 6 | Undo the merge of an absorbed incident | existing `test_undo.py::test_undo_absorb_restores_original_incident_id`; `test_incident_action_manager.py::test_undo_absorb_bumps_both_versions` |
| 7 | Split leaves one report / splits everything | existing `test_split.py::test_split_all_is_rejected`; `test_incident_api.py::test_split_all_is_400`; `ReportList.test.tsx::all selected disables split` |
| 8 | New report near both halves after a split | existing `test_split.py::test_next_report_does_not_rejoin_split_incidents` |
| 9 | Split or undo on a closed incident | existing `test_split.py::test_only_open_incidents_split`, `test_undo.py::test_closed_incident`; `test_incident_detail_domain.py::test_can_undo_false_when_closed`; `ReportList.test.tsx::closed hides checkboxes` |
| 10 | A listed report was moved by someone else | existing `test_split.py::test_a_report_not_in_the_incident`; `test_incident_api.py::test_split_report_not_in_incident_is_400` |
| 11 | Photo file missing | `test_report_photo_manager.py::test_missing_file_is_404`; `ReportPhoto.test.tsx::404 shows Photo unavailable` |
| 12 | `people_in_danger` | `test_incident_detail_domain.py::test_people_in_danger_any_report`; `EmergencyNotice.test.tsx`; priority is untouched (`rules.yaml` gives it 0 points; existing priority tests) |
| 13 | 40 reports | `ReportPhoto.test.tsx::image is lazy`; `IncidentHistory.test.tsx::mobile shows twenty then show all`; `test_incident_detail_manager.py::test_forty_reports_one_round_of_queries` (query count stays constant as reports grow) |

**Spec testing criteria:**
- **Happy path:** tasks 8 (detail), 9 (split, undo), 10 (close, reopen), 11 and 16 (photo), 38/45 (frontend).
- **Stale version changes nothing:** tasks 9 and 10 (row counts before and after).
- **Two-thread split and the 50-loop:** task 12.
- **Undo twice:** existing `test_undo.py::test_undo_twice_is_already_undone`, plus task 15's 409.
- **401 on every endpoint:** task 18.
- **Feature 5 integration after a split:** edge 8 above.

---

## Gate 2 checklist

- [x] Every must-have maps to a task: 1 → 4, 5, 8, 13, 15; 2–3 → 9, 15; 4 → 10, 15; 5 → 7, 11, 16, 17; 6 → (exists) 9, 10, 12; 7 → (exists) 10, 12; 8–9 → (exist) 9; 10 → 1, 2, 6, 10; 11 → 3, 33; 12 → 9, 10; 13 → 19, 30, 45
- [x] R1: split and undo stay in the merge manager; close and reopen take the row lock only, and task 10 asserts no advisory lock
- [x] R2, D6: nothing removes blocks; undo-of-undo and "Move to" aren't built
- [x] R4: locations only through the view (task 5 tests it)
- [x] R13: the error codes and version 1 are used as built; `can_undo` matches the manager's checks
- [x] One migration (0008), mirrored in the model; `test_model_drift.py` and `test_migration_imports.py` cover it
- [x] Layering: routers thin; managers return their own dataclasses; schemas map them; only `IncidentActionManager` commits; domain stays free of the database (`test_layer_imports.py`)
- [x] Nothing hard-deleted; reports and extractions read only
- [x] Every design state, part and responsive width has a task (31–47)
- [x] Tests first; no task over 3 files
- [x] Tests never call model APIs (nothing here calls one)

---

## Decisions made without asking

- **One transaction owner, `IncidentActionManager`.** The merge manager never commits, by design; a thin manager around it keeps routers free of sessions.
- **Version before status for close and reopen**, so a stale page gets the conflict banner rather than a confusing "already closed".
- **Reopen rescores priority**; close doesn't (closed incidents keep their last values, as `rescore` already assumes).
- **Every 409 shows the conflict banner** (departure 6).
- **`can_undo` encodes the manager's failure checks**, so the button shows only when it can work.
- **Same-version stream changes update quietly even while the dispatcher is selecting**, since membership can't have changed; only a new version raises the banner. This also hides the echo of one's own action.
- **Photos are streamed, not signed URLs**, and the public `/media` mount goes.
- **The detail reads `submitted_at` of matched reports that moved away**, so the card's sentence works without a second request.
- **Detail components live in `components/incidentDetail/`**, and `Dialog` and `Toast` in `components/ui/` for Feature 8.
- **The redirect seeds the survivor's cache entry**, so it costs one request.

## Risks

- **Size.** 47 tasks, about 16 hours (backend 6, frontend 10). That is over half of week 4's 15 hours on its own; see the cut order below.
- **The focus trap.** jsdom has no `<dialog>.showModal`, so task 27 hand-builds the trap and `inert`; keyboard-check it in task 47.
- **The stream hold.** The version comparison is the subtle part of the page; task 45 tests it, but it's where bugs will hide.
- **Removing `/media`** could break a dev habit or a script that opens photo URLs directly; nothing in `app/` or `src/` uses `get_url` today.

**If time runs short, cut in this order:** the 1 s changed-section highlight (refetch still happens), the photo 404-vs-network distinction (show "Photo unavailable" for both), the 320 px toolbar wrap, the mobile "Show all" (show every event). Never the 409 handling, the redirect or the 911 notice.

## Questions settled by the lead (2026-12-24)

1. **Removing the `/media` mount** (task 17): approved; nothing outside the repo uses it.
2. **Backfilling `closed_reason`** in 0008: approved as `resolved`, a safety net only, since no closed rows can exist yet.
3. **`stale_reason`** stays in the slot payload; Feature 8 needs it.

## What other week-4 plans must provide or agree

- **Feature 8 (`plan-workorder`):** migration 0009; the `WorkOrderSummary` fields above; its `WorkOrderSummaryReader` swapped into `deps.py`; `components/workOrder/WorkOrderSlot.tsx` taking `incident` and `primaryDemoted`; reuse of `ui/Dialog` and `ui/Toast`; work-order events don't bump `incidents.version`.
- **Feature 11 (`plan-ship`):** the Supabase `MediaStore` needs only `get` for photos (no signed URLs, no `PHOTO_URL_TTL_S`); the `/media` mount is gone, so the hosted service needs no static photo route. CI runs task 12's concurrency tests in plain `pytest` (they take about 20 s); mark them if that's too slow.
