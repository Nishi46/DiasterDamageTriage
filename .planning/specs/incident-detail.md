# Spec: incident-detail

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 7)

---

## Problem

The merge engine (Feature 5) will sometimes be wrong. It may join two separate trees on the same block, or miss that two reports describe one flood. If the dispatcher can't see *why* reports were merged and fix it, wrong merges hide incidents, which is exactly the problem this project exists to solve. The dispatcher also needs every report, photo and transcript for an incident in one place, and a way to close it once it's handled.

## Goal

From the map or list, the dispatcher opens `/dispatch/incident?id=…`. They see:
- every active report in the incident, with its photo, text, transcript and extraction;
- why each report was merged in: distance, similarity and time gap;
- the priority reasons;
- the full history.

From there they can **split** selected reports into a new incident, **undo** a specific merge, or **close** (and reopen) the incident.

Every action:
- is one database transaction;
- writes `incident_events`;
- writes `merge_blocks` for split and undo;
- recalculates the cached fields of every incident it affects;
- is rejected with a 409 if the incident changed since the dispatcher loaded it.

After a split or undo, the separated reports **are never automatically merged back together**.

## User Stories

- As the **dispatcher**, I see each report's photo, words and extracted damage type in one place, so I can judge whether they really describe the same thing.
- As the **dispatcher**, I see "merged because: 34 m apart, 91% similar, 7 minutes apart" for each merge, so I can spot a bad merge quickly.
- As the **dispatcher**, I select two reports and split them into their own incident, so the second tree gets its own pin, priority and work order.
- As the **dispatcher**, I undo one specific merge from the history, so a wrong automatic decision is reversed exactly.
- As the **dispatcher**, I close an incident once it's handled or not actionable, and I can reopen it if I made a mistake.
- As the **dispatcher**, I see a clear "This may be an emergency — call 911" notice when any report suggests people are in danger, because this tool is not an emergency system.
- As the **dispatcher**, if I open a link to an incident that was since merged, I land on the incident it was merged into and am told why.

## Requirements

### Must have
1. **`GET /api/v1/incident?id=`** returns the full detail (see API Changes). If the requested incident has `status = merged`, the server follows `merged_into_id` (up to 10 steps), returns the surviving incident, and sets `redirected_from`.
2. **`POST /api/v1/incident/split`**, with `incident_id`, `report_ids` and `expected_version`.
3. **`POST /api/v1/incident/undo-merge`**, with `incident_id`, `event_id` and `expected_version`.
4. **`POST /api/v1/incident/close`**, with `incident_id`, `expected_version`, `reason` and an optional `note`. **`POST /api/v1/incident/reopen`**, with `incident_id` and `expected_version`.
5. **`GET /api/v1/report/photo?report_id=`** streams a report's photo through `PhotoStore`. Dispatcher login required.
6. **Optimistic concurrency.**
   - Add `incidents.version INTEGER NOT NULL DEFAULT 0`. It goes up by 1 in the same transaction as every event that touches the incident, whether from the dispatcher or the system.
   - Every change request carries `expected_version`. If it doesn't match, the server returns 409 `VERSION_CONFLICT` with the current version.
7. **Row locking.** Every action that changes incidents locks all the incident rows it touches with `SELECT … FOR UPDATE`, in ascending ID order, before checking versions. The merge engine (Feature 5) must lock in the same order, so a dispatcher's split and a worker's merge can never deadlock or both apply against stale data.
8. **Split rules:**
   - Selected reports must be active members of the incident.
   - At least one report must stay behind.
   - A new incident is created, with `create` and `split` events, and the old membership rows are soft-deleted with `removed_by_event_id` set.
   - A `merge_blocks` row is written for **every pair of (moved report, remaining report)**.
   - Cached fields and priority are recalculated for both incidents.
9. **Undo-merge rules:**
   - The target must be a `merge` event on this incident that hasn't already been undone (no event has `reverses_event_id` equal to it).
   - The reports that merge added, and that are still active in this incident, are moved out.
   - If the merge absorbed another incident (its evidence has `absorbed_incident_id`), that incident is **restored**: `status = open`, `merged_into_id = NULL`, and the reports move back under its original ID. Otherwise a new incident is created.
   - Reports already split off since then are skipped, and the response lists them.
   - Writes an `undo` event with `reverses_event_id`, plus `merge_blocks` for every pair (moved report, remaining report).
   - If no reports are still there to move, the event is marked undone and nothing moves.
10. **Close and reopen:**
    - Close sets `status = closed` and writes a `status_change` event with evidence `{from, to, reason, note, actor_name}`. Reasons: `resolved`, `duplicate`, `not_actionable` or `invalid`.
    - Reopen sets it back to `open`.
    - Closed incidents can't be split or undone (409 `INCIDENT_CLOSED`); the dispatcher reopens first.
    - The merge engine only merges into `open` incidents. This is a requirement on Feature 5.
11. **The 911 notice** appears when any active report's current extraction has `people_in_danger: true`. It is shown at the top of the page and next to that report, and doesn't affect priority.
12. **Every change event's evidence records `actor_name`** (the session's display name), together with `actor = dispatcher`.
13. **After any change,** the events written are picked up by the Feature 4 stream, so other dispatchers' maps update on their own.

### Nice to have
- "Move to incident…": move selected reports into another *existing* nearby incident (a split followed by a manual merge).
- Full-screen photo viewer, with arrow keys to move between photos.
- Map snippet on the detail page showing each report's point and the incident's circle.
- `merge_blocks` listed on the page ("Kept separate from: …"), with a button to remove a block.

### Out of scope
- Manually merging two incidents (beyond the "Move to" nice-to-have).
- Editing a report's text or extraction. Reports never change.
- Working out merges and priority. Features 5 and 6 own that logic; this feature calls their recalculation function.
- Work orders (Feature 8). This page only shows a "Draft work order" button and the status of any existing order.
- Producing voice transcripts (Feature 12). This page shows `transcript` if one exists.

---

## Data Model

### Changes to `incidents` (this feature's migration)
| Column | Type | Notes |
|---|---|---|
| version | INTEGER NOT NULL DEFAULT 0 | Goes up by 1 with every event that touches the incident. Used for 409 checks. If Feature 4 added it first, this migration skips it. |
| closed_reason | TEXT | `resolved` \| `duplicate` \| `not_actionable` \| `invalid`. Must be set when `status = closed` and null otherwise (a check constraint). |

### `incident_events.kind`
Adds **`status_change`**, which the contracts already allow but which needs flagging. The `CHECK` constraint and `EventKind` enum are updated.

### Evidence shapes this feature reads and writes
```json
// merge (written by Feature 5; this feature relies on these keys)
{ "report_ids": ["…"], "absorbed_incident_id": null, "distance_m": 34, "similarity": 0.91, "time_gap_s": 420 }
// split (written here)
{ "report_ids": ["…"], "new_incident_id": "…", "actor_name": "Sam" }
// undo (written here; reverses_event_id = the merge event)
{ "report_ids_moved": ["…"], "report_ids_skipped": ["…"], "target_incident_id": "…", "restored": true, "actor_name": "Sam" }
// status_change (written here)
{ "from": "open", "to": "closed", "reason": "resolved", "note": "Crew cleared it", "actor_name": "Sam" }
```
For a split or undo, events are written on **both** incidents (the source and the new or restored one), so each incident's history is complete on its own.

### Tables used, no other changes
`reports`, `report_extractions`, `incident_reports`, `merge_blocks` (as defined in the foundation spec), and `work_orders` (Feature 8; read only, for the status badge).

---

## API Changes

All of these require the dispatcher session (401 otherwise) and use the error format from `_shared-contracts.md`.

### `GET /api/v1/incident?id=6f1…`
```json
{
  "id": "6f1…",
  "redirected_from": null,
  "status": "open",
  "closed_reason": null,
  "version": 4,
  "damage_type": "fallen_tree",
  "priority": 82,
  "priority_reasons": [
    { "code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 30 },
    { "code": "MULTIPLE_REPORTS", "label": "3 reports", "points": 15 }
  ],
  "centroid": { "lat": 40.0123, "lon": -75.1234 },
  "radius_m": 35.0,
  "people_in_danger": false,
  "reports": [
    {
      "id": "a11…",
      "source": "resident",
      "text": "Huge tree down across Maple, can't get past",
      "transcript": null,
      "photo_url": "/api/v1/report/photo?report_id=a11…",
      "location": { "lat": 40.0124, "lon": -75.1235 },
      "location_accuracy_m": 12.0,
      "location_source": "gps",
      "submitted_at": "2026-12-22T14:02:05Z",
      "created_at": "2026-12-22T14:02:11Z",
      "extraction": {
        "status": "succeeded", "model": "gemini-2.5-flash",
        "damage_type": "fallen_tree", "severity": "high",
        "hazards": { "road_blocked": true, "live_wire": false, "structure_hit": false, "vehicle_involved": false, "water_depth": "none" },
        "summary": "Large oak across both lanes of Maple St.", "people_in_danger": false, "confidence": 0.86
      },
      "joined_by_event_id": "e01…",
      "merge_evidence": null
    },
    {
      "id": "b22…",
      "text": null,
      "transcript": "There's a tree blocking Maple by the school",
      "joined_by_event_id": "e05…",
      "merge_evidence": { "distance_m": 34, "similarity": 0.91, "time_gap_s": 420 }
    }
  ],
  "history": [
    { "id": "e05…", "kind": "merge", "actor": "system", "actor_name": null, "created_at": "…",
      "evidence": { "report_ids": ["b22…"], "distance_m": 34, "similarity": 0.91, "time_gap_s": 420 },
      "can_undo": true, "undone_by_event_id": null }
  ],
  "work_order": { "id": "w1…", "status": "draft", "is_stale": false }
}
```
- `reports` lists the active members, oldest first. `merge_evidence` is null for the report that created the incident.
- `history` is every event on this incident, newest first. `can_undo` is true only for an un-undone `merge` while the incident is `open`.
- `extraction` is the current extraction, or `{ "status": "pending" }` if none has succeeded yet.
- `photo_url` is null when there's no photo.
- Errors: 404 `INCIDENT_NOT_FOUND`; 400 `VALIDATION_ERROR` for a malformed ID.

### `POST /api/v1/incident/split`
```json
// request
{ "incident_id": "6f1…", "report_ids": ["b22…"], "expected_version": 4 }
// 200
{
  "source": { "id": "6f1…", "version": 5, "report_count": 2, "priority": 70 },
  "created": { "id": "9c3…", "version": 1, "report_count": 1, "priority": 55 },
  "merge_blocks_created": 2
}
```
Errors:
- 409 `VERSION_CONFLICT` with `details: [{"field": "expected_version", "message": "current is 5"}]`
- 409 `INCIDENT_CLOSED`, 409 `INCIDENT_NOT_OPEN` (merged)
- 400 `CANNOT_SPLIT_ALL` (at least one report must stay)
- 400 `REPORT_NOT_IN_INCIDENT`
- 400 `VALIDATION_ERROR` (empty `report_ids`)

### `POST /api/v1/incident/undo-merge`
```json
// request
{ "incident_id": "6f1…", "event_id": "e05…", "expected_version": 4 }
// 200
{
  "source": { "id": "6f1…", "version": 5, "report_count": 2, "priority": 70 },
  "target": { "id": "77d…", "version": 3, "report_count": 1, "priority": 55, "restored": true },
  "report_ids_moved": ["b22…"],
  "report_ids_skipped": [],
  "merge_blocks_created": 2
}
```
Errors: 409 `VERSION_CONFLICT`, 409 `INCIDENT_CLOSED`, 409 `ALREADY_UNDONE`, 400 `EVENT_NOT_UNDOABLE` (not a merge, or belongs to another incident), 404 `EVENT_NOT_FOUND`.

### `POST /api/v1/incident/close`
```json
{ "incident_id": "6f1…", "expected_version": 5, "reason": "resolved", "note": "Crew cleared it" }
// 200 → { "id": "6f1…", "status": "closed", "closed_reason": "resolved", "version": 6 }
```
### `POST /api/v1/incident/reopen`
```json
{ "incident_id": "6f1…", "expected_version": 6 }
// 200 → { "id": "6f1…", "status": "open", "closed_reason": null, "version": 7 }
```
Errors: 409 `VERSION_CONFLICT`; 409 `INVALID_STATUS_TRANSITION` (closing a closed incident, reopening an open one, or acting on a merged one); 400 `VALIDATION_ERROR` (unknown reason; a note over 500 characters).

### `GET /api/v1/report/photo?report_id=a11…`
Returns `200` with `image/jpeg` and `Cache-Control: private, max-age=3600`; 404 `PHOTO_NOT_FOUND`; 401 without a session.

---

## Frontend Changes

### Files
| File | Change |
|---|---|
| `frontend/src/api/incident.ts` | `getIncident(id)`, `splitIncident(req)`, `undoMerge(req)`, `closeIncident(req)`, `reopenIncident(req)` |
| `frontend/src/types/incident.ts` | Adds the detail types below (alongside Feature 4's types) |
| `frontend/src/routes/dispatch/IncidentPage.tsx` | Route `/dispatch/incident?id=`. Reads `id`, and replaces the URL when `redirectedFrom` is set. |
| `frontend/src/components/incident/IncidentHeader.tsx` | Band badge plus number, type, status, close/reopen, "Draft work order" or the work order status |
| `frontend/src/components/incident/EmergencyNotice.tsx` | 911 banner, `role="alert"` |
| `frontend/src/components/incident/PriorityReasons.tsx` | Reasons list with points |
| `frontend/src/components/incident/ReportCard.tsx` | Photo, text, transcript, location and accuracy, extraction chips, merge evidence, a selection checkbox |
| `frontend/src/components/incident/ReportList.tsx` | Report cards plus a selection toolbar ("Split 2 reports into new incident") |
| `frontend/src/components/incident/IncidentHistory.tsx` | Timeline with an "Undo this merge" button on rows that can be undone |
| `frontend/src/components/incident/ConfirmDialog.tsx` | Accessible confirmation for split, undo and close (close includes the reason select and note) |
| `frontend/src/components/incident/ConflictBanner.tsx` | "This incident changed while you were looking. Reload to see the latest." |
| `frontend/src/lib/evidence.ts` | `formatEvidence(e)` → "34 m apart · 91% similar · 7 min apart" |

Data fetching: the TanStack Query key is `['incident', id]`. The page also listens to the Feature 4 stream and refetches when an `incident.updated` event for this ID arrives. If the dispatcher has reports selected or a dialog open, it shows the `ConflictBanner` instead of refetching underneath them.

### Types
```ts
export interface MergeEvidence { distanceM?: number; similarity?: number; timeGapS?: number }
export interface Extraction {
  status: 'succeeded' | 'failed' | 'pending'; model?: string
  damageType?: DamageType | null; severity?: 'low' | 'medium' | 'high' | null
  hazards?: { roadBlocked: boolean; liveWire: boolean; structureHit: boolean; vehicleInvolved: boolean; waterDepth: 'none' | 'shallow' | 'deep' }
  summary?: string | null; peopleInDanger?: boolean; confidence?: number
}
export interface IncidentReport {
  id: string; source: 'resident' | 'simulator' | 'eval'; text: string | null; transcript: string | null
  photoUrl: string | null; location: { lat: number; lon: number } | null; locationAccuracyM: number | null
  locationSource: 'gps' | 'exif' | 'manual' | 'landmark' | 'none'; submittedAt: string; createdAt: string
  extraction: Extraction; joinedByEventId: string; mergeEvidence: MergeEvidence | null
}
export type EventKind = 'create' | 'merge' | 'split' | 'undo' | 'status_change'
export interface IncidentEvent { id: string; kind: EventKind; actor: 'system' | 'dispatcher'; actorName: string | null
  createdAt: string; evidence: Record<string, unknown>; canUndo: boolean; undoneByEventId: string | null }
export type ClosedReason = 'resolved' | 'duplicate' | 'not_actionable' | 'invalid'
export interface IncidentDetail {
  id: string; redirectedFrom: string | null; status: IncidentStatus; closedReason: ClosedReason | null; version: number
  damageType: DamageType | null; priority: number | null; priorityReasons: PriorityReason[]
  centroid: { lat: number; lon: number } | null; radiusM: number | null; peopleInDanger: boolean
  reports: IncidentReport[]; history: IncidentEvent[]
  workOrder: { id: string; status: 'draft' | 'approved' | 'rejected'; isStale: boolean } | null
}
export interface SplitRequest { incidentId: string; reportIds: string[]; expectedVersion: number }
export interface UndoMergeRequest { incidentId: string; eventId: string; expectedVersion: number }
export interface CloseRequest { incidentId: string; expectedVersion: number; reason: ClosedReason; note?: string }
```

### UI behavior
- **Split:** checking one or more report cards shows a sticky toolbar: "Split N reports into a new incident". If every report is checked, the button is disabled and reads "Leave at least one report". Confirming opens a dialog that explains: "These reports will become a separate incident and won't be merged back automatically." On success, a toast "Split into new incident" with an "Open new incident" link; the page updates from the response and then refetches.
- **Undo:** each history row that can be undone has "Undo this merge". The confirmation dialog lists the reports that will move out. On success the toast says "Restored incident …" or "Moved to new incident …", and also lists any reports skipped.
- **Close:** a "Close incident" button opens a dialog with a reason select (required) and a note (optional, 500 characters maximum). A closed incident shows a grey "Closed — resolved" banner with a "Reopen" button; the split checkboxes and undo buttons are hidden.
- **Version conflict (409):** the action dialog closes, the `ConflictBanner` appears with a "Reload" button, and the dispatcher's selection is kept until they reload.
- **Redirect:** if `redirectedFrom` is set, the URL is replaced with the surviving ID and an info banner reads "The incident you opened was merged into this one."
- **Changes from other dispatchers:** when the stream says this incident changed and nothing is selected, the page refetches quietly and the changed sections highlight for 1 s.

### Layout
| Width | Layout |
|---|---|
| 375 px | Single column: header → emergency notice → priority reasons → report cards (photo full width) → history (collapsed accordion). The selection toolbar sticks to the bottom of the screen. |
| 768 px | Single column. Report cards show the photo (240 px) beside the text. History is expanded. |
| 1440 px | Two columns: left (60%) header, notice, reasons and report cards; right (40%) a sticky panel with the history timeline and work order status. |

### States
| State | What shows |
|---|---|
| Loading | Skeleton header, 2 skeleton report cards and a skeleton timeline. |
| Empty | Not possible for an open incident (it always has at least one report). A closed incident with 0 active reports shows "No active reports — all were split or moved." |
| Not found (404) | "This incident doesn't exist." with "Back to map". |
| Error | The API's `error.message` with "Retry". Any data already shown stays visible. |
| Extraction pending | The report card shows "Analyzing…" chips with a spinner (`aria-busy`). |
| Extraction failed | The report card shows "Couldn't analyze this report" with the raw text still visible. |
| Photo failed to load | A placeholder reading "Photo unavailable", with the alt text kept. |
| Success | Toasts for split, undo, close and reopen, sent to an `aria-live="polite"` region. |

### Accessibility
- **Report cards** are `article` elements. Each selection checkbox's label includes the report summary, so it isn't just "Select".
- **Photos** have alt text "Photo from report submitted at {time}: {extraction summary}".
- **The history timeline** is an ordered list; each undo button's label names the merge: "Undo merge of 1 report from 14:09".
- **Dialogs** keep focus inside while open, close on Esc, and return focus to the button that opened them.
- **The 911 notice** uses `role="alert"`, a warning icon and text, not color alone.
- **The priority band** shows as text and a number, as on the map screen. Merge evidence is text, never just a color bar.
- **Touch targets** are at least 44×44 px; the checkbox hit area is the whole card header.

---

## Edge Cases

1. **Two dispatchers split the same incident at the same moment.** Both send `expected_version: 4`. The first locks the row, applies the split and moves the version to 5. The second finds version 5 after taking the lock and gets 409 `VERSION_CONFLICT`.
2. **The worker merges a new report into the incident while the dispatcher is splitting it.** Both lock the incident rows in ascending ID order, so one waits for the other. If the worker goes first, the dispatcher gets a 409 and reloads to see the new report.
3. **The dispatcher opens a link to an incident that was merged.** The server follows `merged_into_id` (up to 10 steps) and returns the survivor with `redirected_from`. A loop or a chain over 10 steps returns 500 `MERGE_CHAIN_INVALID` and is logged; this would be a bug.
4. **Undoing an older merge after later merges.** Only the reports that merge added, and that are still active here, move out. Later merges are untouched, and skipped reports are listed.
5. **Undoing a merge whose reports were all split off already.** It writes an `undo` event with no reports moved, so the merge can no longer be undone, and returns `report_ids_moved: []`.
6. **Undoing the merge of an incident that was absorbed.** The original incident is restored under its old ID, so its history continues and any links to it still work.
7. **A split leaves a single report, or the dispatcher tries to split everything.** Leaving one report is allowed; splitting every report returns 400 `CANNOT_SPLIT_ALL`, since that would just be the same incident under a new ID.
8. **A new report arrives near both incidents after a split.** It can merge into either one, but the merge engine checks `merge_blocks` for every pair, so it can't bridge the two groups the dispatcher separated. This needs a test in Feature 5.
9. **Split or undo on a closed incident.** It returns 409 `INCIDENT_CLOSED`, and the UI hides those controls.
10. **A report in the request has since been moved by someone else.** It returns 400 `REPORT_NOT_IN_INCIDENT`, unless the version check already returned 409.
11. **A photo file is missing from storage.** The photo endpoint returns 404 and the card shows the placeholder; the rest of the page still works.
12. **Any report has `people_in_danger: true`.** The 911 notice shows, and priority is unchanged.
13. **An incident has 40 reports** (storm replay). Photos load lazily (`loading="lazy"`), and on mobile the history shows the 20 newest events with "Show all".

---

## Testing Criteria

### Happy path
- `GET /incident` returns the reports (oldest first), each with its current extraction and merge evidence, plus the history (newest first) and the priority reasons.
- Split creates a new incident with the selected reports. The old membership rows are soft-deleted with `removed_by_event_id` set, `merge_blocks` exist for every moved × remaining pair, both incidents' versions go up and their cached fields are recalculated, and `split` events exist on both.
- Undoing the merge of a single report creates a new incident for it, writes the `undo` event with `reverses_event_id` and creates the blocks.
- Undoing a merge that absorbed an incident restores that incident's ID, sets it to `open` and clears `merged_into_id`.
- Close, then reopen, moves through `open → closed → open` with `status_change` events and the right `closed_reason`.
- The photo endpoint returns the image to a logged-in dispatcher.
- Frontend: selecting reports shows the toolbar; selecting all disables split; a 409 shows the conflict banner; a redirect replaces the URL and shows the banner; the 911 notice appears when the flag is true.

### Edge cases
- A stale `expected_version` returns 409, and nothing changes in the database (checked by counting rows before and after).
- A concurrency test: two threads split the same incident with the same version, and exactly one succeeds.
- A concurrency test: a worker merge and a dispatcher split run at the same time with no deadlock (run in a loop 50 times).
- Undoing the same event twice: the second time returns 409 `ALREADY_UNDONE`.
- Undoing an older merge after a newer one: only the older merge's reports move, and the skipped ones are reported.
- Splitting every report returns 400 `CANNOT_SPLIT_ALL`.
- An integration test with Feature 5: after a split, a new report placed between the two groups doesn't merge them back together.
- A merge chain A→B→C resolves to C; a loop returns `MERGE_CHAIN_INVALID`.
- Every endpoint returns 401 without a session.

---

## Dependencies

- Feature 1: the schema (`incident_reports`, `incident_events`, `merge_blocks`).
- Feature 4: the dispatcher session, the stream, the shared API client and the incident types.
- Feature 5: the merge evidence format above, locking in the same order, respecting `merge_blocks`, and merging only into `open` incidents. It also provides the function that recalculates cached fields.
- Feature 6: `recompute_priority(incident_id)`, called inside the same transaction.
- Feature 2: the `PhotoStore` interface (`open(key)`).
- Feature 8 adds the work order section; until then `work_order` is always `null`.

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (one transaction per action, a 409 on a stale version, no automatic re-merge after split or undo)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] Data model: `version` and `closed_reason` added to `incidents`, with types and a check
- [x] Column types correct (INTEGER, TEXT with a CHECK)
- [x] Soft delete: membership changes soft-delete `incident_reports` rows; nothing is hard-deleted
- [x] Endpoints follow `/api/v1`, use GET with query parameters and POST for actions, no path parameters, and snake_case JSON with examples
- [x] Frontend Changes section with files, types, components, API client, states, layouts and accessibility
- [x] 13 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed

---

## Decisions made without asking

- **Conflict handling:** an `incidents.version` integer, `expected_version` on every change, and a 409. Alternative: last write wins. Why: two dispatchers, or a dispatcher racing the worker, would otherwise silently undo each other's work.
- **Locking:** `SELECT … FOR UPDATE` on all affected incidents in ascending ID order, used by Feature 5 too. Alternative: an advisory lock per incident. Why: ordinary row locks, and a fixed order prevents deadlocks.
- **Merge blocks:** every pair (moved, remaining) is blocked, not just a single representative pair. Alternative: one block between the two incidents. Why: blocks are between reports, and the merge engine checks pairs of reports, so blocking every pair is the only complete guarantee.
- **Undoing an absorbed incident restores its original ID.** Alternative: always create a new incident. Why: keeps the history and existing links (and any work order) attached to the right incident.
- **Open of a merged incident:** the server follows the merge chain and returns `redirected_from`. Alternative: return 410 and let the client redirect. Why: one round trip, and links still work.
- **Close/reopen use the contract's flagged `status_change` event kind** with evidence, not new `close`/`reopen` kinds. Alternative: separate kinds. Why: one kind already covers it, and it was already named in the contract as allowed.
- **Closed incidents never receive new merges.** Alternative: merging into a closed incident reopens it. Why: a report after a crew has cleared the damage is more likely new damage. This is a requirement on Feature 5.
- **Photos are served through an authenticated API endpoint.** Alternative: public storage URLs. Why: works the same for local folders and Supabase, and keeps photos private.
- **Detail payload:** one `GET` returns everything (reports, history, work order status). Alternative: separate endpoints per section. Why: fewer requests, and incidents are small (at most about 40 reports).

## Open questions for the user

- **Flag for Feature 5 (no conflict, a dependency):** merge events must record `report_ids` and `absorbed_incident_id` in their evidence, lock in the same ID order, and only merge into `open` incidents. Please confirm Feature 5's spec matches.
- **Flag, a schema change:** `incidents.version` and `incidents.closed_reason` are added to the foundation schema. If you'd rather, I can move them into the foundation migration so Feature 4 can rely on `version` from the start.
- **Is a manual "Move to existing incident"** needed for the demo, or is split plus undo enough?

---

## Reconciliation (2026-12-22)

See `_shared-contracts.md` → *Cross-spec resolutions*. Where this spec says otherwise, these win:

- **R1:** split and undo call `MergeManager.split` and `MergeManager.undo` (Feature 5), which take the type lock and then the row locks. The router only checks the request and passes `expected_version`.
- **R2:** the button to remove a merge block is cut from v1. Blocks are listed but can't be removed.
- **R4:** report locations come from `report_effective_locations`.

---

## Open questions resolved (2026-12-22)

The user accepted the defaults. See `_shared-contracts.md` → *User decisions*.

- D6: undoing an undo, removing blocks and moving a report to another incident are all deferred to after v1.

---

## Built as planned (2026-12-25)

`plans/incident-detail.md` departs from this spec in these ways, which win:
- **R13 error codes:** an emptying split is `SPLIT_WOULD_EMPTY_INCIDENT`; undo with nothing left is `NOTHING_TO_UNDO`, and no empty undo event is written. `incidents.version` starts at 1.
- **No version or reason columns are added:** they already existed. Migration 0008 only adds the `closed_reason` CHECK, backfilling `resolved`.
- **Validation errors are 422,** per the contracts. Every 409 shows the conflict banner.
- **The detail payload** adds the matched report's ID and sent time, the absorbed incident's ID, `updated_at`, the band and capped flag, the location source, the low-confidence flag, and a `failed` extraction status. It drops `transcript` and `report_number`.
- **Photos** are streamed through `MediaStore.get` by an authenticated endpoint, and the public `/media` mount is removed.
- **D14 cuts:** the 1 s highlight, the separate photo-load failure state, the 320 px toolbar wrap and mobile "Show all".
- **The design's changes** (see `design/screens/incident-detail.md`): radio close reasons, undo links on report cards, distance from the incident centre, and toasts with links that stay until dismissed.
