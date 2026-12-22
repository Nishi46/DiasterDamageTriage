# Spec: work-order

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 8)

---

## Problem

Once the dispatcher knows what needs a crew first, they still have to write up the job: where it is, what's there, what hazards the crew faces, and what to bring. Doing that by hand for dozens of incidents after a storm is slow and inconsistent. But a machine sending crews out by itself is not acceptable: a person must check and approve every order. And if the incident changes after the order was drafted (a merge or split), the draft must not be approved without the dispatcher noticing.

## Goal

From an open incident, the dispatcher clicks **"Draft work order"**. Within **5 seconds** they get an editable draft that has:
- the location, damage type, hazards, priority and reasons, copied from the incident at that moment;
- the suggested crew and equipment, and safety notes, from fixed rules;
- a written description, drafted by the LLM when it's available, or from a template otherwise.

They edit it, then **approve** or **reject** it. Approval is the only thing that counts as dispatched. A draft whose incident has changed since drafting is marked **stale** and can't be approved until it's refreshed.

## User Stories

- As the **dispatcher**, I get a ready-to-edit work order in one click, so writing up each job takes seconds rather than minutes.
- As the **dispatcher**, I see safety notes, such as "Treat line as live — stay 10 m back", on every downed-line order, so crews are warned every time.
- As the **dispatcher**, I can see whether the description was written by AI or a template, so I know how carefully to check it.
- As the **dispatcher**, I'm stopped from approving a draft whose incident has since gained or lost reports, so a crew isn't sent with old information.
- As the **dispatcher**, I reject a draft with a reason, so there's a record of why no crew was sent.
- As the **dispatcher**, my name is recorded on approvals and rejections.

## Requirements

### Must have
1. **`POST /api/v1/work-order/draft`** with `incident_id`. It creates a draft, or returns the incident's existing active draft. Only `open` incidents can have a draft.
2. **Drafting, in two layers:**
   - **Structured fields** are always filled by fixed rules from the incident:
     - `title`, for example "Fallen tree — Maple St (3 reports)";
     - `damage_type`, `priority`, `priority_reasons`, `hazards` (combined across reports: true if any report says true; the deepest `water_depth`) and `location` (the centroid) with `radius_m`;
     - `location_note`, from the extractions' `location_hint`;
     - `crew_type`, `equipment` and `safety_notes` from a YAML rules file (`work_order_rules.yaml`), looked up by damage type and hazard.
   - **The description** is a 2–4 sentence paragraph.
     - The LLM (Gemini, then Ollama) gets **only** the structured fields and the extraction summaries, never the raw report text, with an instruction not to add facts.
     - The output is checked: plain text, at most 800 characters.
     - On any LLM failure (timeout of `WORK_ORDER_LLM_TIMEOUT_S`, default 8 s; daily limit used up; failed check), the system **falls back to a template** filled from the structured fields.
     - `description_source` records `llm` or `template`, and `description_model` records which model, if any.
     - `WORK_ORDER_USE_LLM=false` forces the template, which keeps evals and the replay consistent.
3. **Editing.** `POST /api/v1/work-order/update` can change `title`, `description`, `location_note`, `crew_type`, `equipment`, `safety_notes` and `dispatcher_notes`. Every field changed by hand is added to `edited_fields`. Only drafts can be edited.
4. **Stale drafts.** `work_orders.incident_version` saves `incidents.version` (Feature 7) at drafting time. The draft is **stale** when the incident's current version differs, or the incident is no longer `open`. This is worked out on every read, not stored.
5. **Refresh.** `POST /api/v1/work-order/refresh` rebuilds every field **except those in `edited_fields`**, and updates `incident_version`. If the incident is no longer open, it returns 409 `INCIDENT_NOT_OPEN`.
6. **Approve.** `POST /api/v1/work-order/approve`, with `id` and `version`:
   - Only for drafts that aren't stale. A stale draft returns 409 `WORK_ORDER_STALE`.
   - Sets `status = approved`, `decided_by` (the session display name) and `decided_at`.
   - Writes a `work_order_approved` incident event, which the live map stream picks up.
   - The order can't be changed after approval.
7. **Reject.** `POST /api/v1/work-order/reject`, with `id`, `version` and `reason` (required, 1–500 characters). It sets `status = rejected` and the decision fields, and writes a `work_order_rejected` event. The incident can then be drafted again.
8. **Read.** `GET /api/v1/work-order?id=` returns the order plus `is_stale`, `stale_reason` and the incident's current summary.
9. **Conflicts between dispatchers.** `work_orders.version` goes up on every change, and update, refresh, approve and reject all require it. A mismatch returns 409 `VERSION_CONFLICT`.
10. **One active draft per incident** (a unique partial index). There can be several approved or rejected orders over time, for example after reopening.
11. **The screen** `/dispatch/work-order?id=` (see Frontend Changes), plus Feature 7's header button changing from "Draft work order" to "View work order (draft / approved)".

### Nice to have
- `POST /api/v1/work-orders/list` with filters for status and date, and a `/dispatch/work-orders` page.
- A printable view of an approved order (print CSS).
- Highlighting what changed between the old and refreshed versions of a stale draft.

### Out of scope
- Assigning a crew, scheduling, or tracking crews and work progress.
- Sending the order anywhere: email, SMS or another system. "Approved" is the end of this prototype's flow.
- Several work orders for one incident at the same time.
- Changing an approved order. To redo it, reopen or split the incident and draft again.
- Approval automatically closing the incident. The dispatcher closes it when the work is done (Feature 7).

---

## Data Model

### `work_orders` (new)
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | `uuid_generate_v4()` |
| incident_id | UUID NOT NULL | No foreign key; the application checks it exists and is `open` when drafting. |
| incident_version | INTEGER NOT NULL | `incidents.version` when drafted or last refreshed. |
| status | TEXT NOT NULL | `draft` \| `approved` \| `rejected` (a check) |
| version | INTEGER NOT NULL DEFAULT 0 | Used for 409 conflict checks. |
| title | TEXT NOT NULL | |
| description | TEXT NOT NULL | |
| description_source | TEXT NOT NULL | `llm` \| `template` |
| description_model | TEXT | Null when `template`. |
| prompt_version | TEXT | Null when `template`. |
| damage_type | TEXT | Copied from the incident. |
| priority | INTEGER | Copied. |
| priority_reasons | JSONB NOT NULL DEFAULT '[]' | Copied. |
| hazards | JSONB NOT NULL DEFAULT '{}' | Combined across reports. |
| location | geography(Point, 4326) | Copied centroid. Nullable if the incident has no location. |
| radius_m | DOUBLE PRECISION | |
| location_note | TEXT | |
| crew_type | TEXT NOT NULL | For example `tree_crew`, `road_crew`, `flood_response`, `utility_liaison` (values come from the rules file, not a check) |
| equipment | JSONB NOT NULL DEFAULT '[]' | List of text |
| safety_notes | JSONB NOT NULL DEFAULT '[]' | List of text |
| dispatcher_notes | TEXT | |
| edited_fields | JSONB NOT NULL DEFAULT '[]' | For example `["description", "equipment"]` |
| decided_by | TEXT | Session display name. Must be set when status is approved or rejected (a check). |
| decided_at | TIMESTAMPTZ | Same rule as `decided_by`. |
| rejection_reason | TEXT | Must be set only when status is `rejected` (a check). |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |
| updated_at | TIMESTAMPTZ | Set by the `update_updated_at()` trigger. |
| deleted_at | TIMESTAMPTZ | Soft delete, used only for clearing test data. |

Indexes:
- `idx_work_orders_incident_id_draft_unique` on `incident_id` WHERE `status = 'draft' AND deleted_at IS NULL`. This enforces one active draft per incident.
- `idx_work_orders_incident_id` on (`incident_id`, `created_at` DESC) WHERE `deleted_at IS NULL`
- `idx_work_orders_status` on (`status`, `updated_at` DESC) WHERE `deleted_at IS NULL`

### `incident_events.kind` additions (contract-allowed `work_order_*`, flagged)
`work_order_drafted`, `work_order_approved` and `work_order_rejected`, with evidence `{ "work_order_id": "…", "actor_name": "Sam", "reason": "…" }`.

These events **do not** raise `incidents.version`. A work order event doesn't change what is in the incident, so it must not make its own draft stale.

### `work_order_rules.yaml` (config, in the backend)
```yaml
fallen_tree:
  crew_type: tree_crew
  equipment: [chainsaw, chipper, cones]
  safety_notes: ["Check for wires tangled in branches before cutting."]
flooding:
  crew_type: flood_response
  equipment: [barricades, pump, "road closed signs"]
  safety_notes: ["Do not drive through standing water."]
road_damage:
  crew_type: road_crew
  equipment: [cones, "cold patch", "warning signs"]
  safety_notes: []
downed_line:
  crew_type: utility_liaison
  equipment: [cones, "caution tape"]
  safety_notes: ["Treat line as live — keep everyone 10 m back.", "Notify the utility; city crews do not touch lines."]
hazard_overrides:
  road_blocked: { equipment_add: ["detour signs"], safety_add: ["Set up traffic control before work starts."] }
  live_wire:   { crew_type: utility_liaison, safety_add: ["Treat line as live — keep everyone 10 m back."] }
  water_depth_deep: { equipment_add: [pump], safety_add: ["Water may hide damaged road surface."] }
```
Overrides are applied in the order listed, and repeated notes are removed. The rules are data that can be tested, never generated by the LLM.

### Description template (the fallback)
`"{damage_label} reported at {location_note or 'the marked location'} ({report_count} reports, priority {priority}). {hazard_sentence} Bring: {equipment_list}. {safety_sentence}"`

---

## API Changes

All of these require the dispatcher session (401 otherwise), use the error format from `_shared-contracts.md`, and use snake_case JSON.

### `POST /api/v1/work-order/draft`
```json
// request
{ "incident_id": "6f1…" }
// 200 (created) or 200 (existing draft returned; "created": false)
{
  "created": true,
  "work_order": {
    "id": "w1…", "incident_id": "6f1…", "incident_version": 5, "status": "draft", "version": 0,
    "title": "Fallen tree — near the school on Maple (3 reports)",
    "description": "A large oak is down across both lanes of Maple St near the school, blocking traffic. Three residents reported it. No live wires were mentioned. Bring cutting and traffic control equipment.",
    "description_source": "llm", "description_model": "gemini-2.5-flash", "prompt_version": "wo-v1",
    "damage_type": "fallen_tree", "priority": 82,
    "priority_reasons": [{ "code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 30 }],
    "hazards": { "road_blocked": true, "live_wire": false, "structure_hit": false, "vehicle_involved": false, "water_depth": "none" },
    "location": { "lat": 40.0123, "lon": -75.1234 }, "radius_m": 35.0,
    "location_note": "near the school on Maple",
    "crew_type": "tree_crew",
    "equipment": ["chainsaw", "chipper", "cones", "detour signs"],
    "safety_notes": ["Check for wires tangled in branches before cutting.", "Set up traffic control before work starts."],
    "dispatcher_notes": null, "edited_fields": [],
    "decided_by": null, "decided_at": null, "rejection_reason": null,
    "is_stale": false, "stale_reason": null,
    "created_at": "2026-12-22T14:12:00Z", "updated_at": null
  }
}
```
Errors: 404 `INCIDENT_NOT_FOUND`; 409 `INCIDENT_NOT_OPEN`. The LLM failing is **not** an error; the draft falls back to the template.

### `GET /api/v1/work-order?id=w1…`
Returns 200 with the same `work_order` shape plus `"incident": { "id", "status", "version", "report_count", "priority" }`, or 404 `WORK_ORDER_NOT_FOUND`.

`stale_reason` is one of:
- `INCIDENT_CHANGED` (the incident's version differs)
- `INCIDENT_MERGED` (the incident was merged into another; includes `merged_into_id`)
- `INCIDENT_CLOSED`
- `null`

### `POST /api/v1/work-order/update`
```json
{ "id": "w1…", "version": 0, "description": "…edited…", "equipment": ["chainsaw", "cones"] }
// 200 → work_order with version 1, edited_fields ["description","equipment"]
```
- Only the fields listed in requirement 3 are accepted. Unknown fields return 400 `VALIDATION_ERROR`.
- Limits: title 1–120 characters; description 1–2000; location_note at most 300; equipment and safety_notes at most 20 items of at most 120 characters each; dispatcher_notes at most 1000.
- Errors: 409 `VERSION_CONFLICT`; 409 `WORK_ORDER_NOT_DRAFT`.

### `POST /api/v1/work-order/refresh`
```json
{ "id": "w1…", "version": 1 }
// 200 → work_order rebuilt except edited_fields; incident_version updated; version 2; is_stale false
```
Errors: 409 `VERSION_CONFLICT`, 409 `WORK_ORDER_NOT_DRAFT`, 409 `INCIDENT_NOT_OPEN` (the draft can only be rejected; the UI then links to the surviving incident if it was merged).

### `POST /api/v1/work-order/approve`
```json
{ "id": "w1…", "version": 2 }
// 200 → work_order with status "approved", decided_by "Sam", decided_at set
```
Errors: 409 `WORK_ORDER_STALE` (with `stale_reason` in `details`), 409 `VERSION_CONFLICT`, 409 `WORK_ORDER_NOT_DRAFT`.

Approve happens in one transaction:
1. Lock the work order **and** the incident with `FOR UPDATE`, in the order incident then work order.
2. Check staleness against the locked incident version.
3. Update the order.
4. Insert the `work_order_approved` event.

### `POST /api/v1/work-order/reject`
```json
{ "id": "w1…", "version": 2, "reason": "Duplicate of a job already assigned by phone" }
// 200 → work_order with status "rejected"
```
A stale draft **can** be rejected. Errors: 409 `VERSION_CONFLICT`, 409 `WORK_ORDER_NOT_DRAFT`, 400 `VALIDATION_ERROR` (missing reason).

---

## Frontend Changes

### Files
| File | Change |
|---|---|
| `frontend/src/api/workOrder.ts` | `draftWorkOrder(incidentId)`, `getWorkOrder(id)`, `updateWorkOrder(req)`, `refreshWorkOrder(req)`, `approveWorkOrder(req)`, `rejectWorkOrder(req)` |
| `frontend/src/types/workOrder.ts` | Types below |
| `frontend/src/routes/dispatch/WorkOrderPage.tsx` | Route `/dispatch/work-order?id=` |
| `frontend/src/components/workOrder/WorkOrderForm.tsx` | Editable fields; marks fields with unsaved changes |
| `frontend/src/components/workOrder/ListEditor.tsx` | Add, remove and reorder text items (equipment, safety notes), all by keyboard |
| `frontend/src/components/workOrder/SourceBadge.tsx` | "AI-drafted — check before approving" or "Template", as text plus an icon |
| `frontend/src/components/workOrder/StaleBanner.tsx` | Explains the stale reason, with a "Refresh draft" button (or "Go to merged incident") |
| `frontend/src/components/workOrder/DecisionBar.tsx` | Sticky bar: Save · Approve · Reject |
| `frontend/src/components/workOrder/RejectDialog.tsx` | Reason (required), focus kept inside |
| `frontend/src/components/workOrder/ApprovedSummary.tsx` | Read-only view after a decision, showing who and when |
| `frontend/src/components/incident/IncidentHeader.tsx` | (Feature 7 file) The button changes to "Draft work order" / "View work order · Draft · Stale" / "View work order · Approved" |

Data fetching: the TanStack Query key is `['workOrder', id]`. It also refetches when the stream sends `incident.updated` for the order's incident, so the stale banner appears without reloading. Approve, reject and save update the cache directly from the response (no flash), and mark `['incident', incidentId]` and `['incidents', …]` as out of date without immediately refetching them.

### Types
```ts
export type WorkOrderStatus = 'draft' | 'approved' | 'rejected'
export type StaleReason = 'INCIDENT_CHANGED' | 'INCIDENT_MERGED' | 'INCIDENT_CLOSED' | null
export interface WorkOrder {
  id: string; incidentId: string; incidentVersion: number; status: WorkOrderStatus; version: number
  title: string; description: string; descriptionSource: 'llm' | 'template'; descriptionModel: string | null; promptVersion: string | null
  damageType: DamageType | null; priority: number | null; priorityReasons: PriorityReason[]
  hazards: { roadBlocked: boolean; liveWire: boolean; structureHit: boolean; vehicleInvolved: boolean; waterDepth: 'none' | 'shallow' | 'deep' }
  location: { lat: number; lon: number } | null; radiusM: number | null; locationNote: string | null
  crewType: string; equipment: string[]; safetyNotes: string[]; dispatcherNotes: string | null; editedFields: string[]
  decidedBy: string | null; decidedAt: string | null; rejectionReason: string | null
  isStale: boolean; staleReason: StaleReason; mergedIntoId?: string | null
  createdAt: string; updatedAt: string | null
}
export interface WorkOrderUpdate { id: string; version: number; title?: string; description?: string; locationNote?: string
  crewType?: string; equipment?: string[]; safetyNotes?: string[]; dispatcherNotes?: string }
```

### UI behavior
- **"Draft work order"** on the incident page shows a "Drafting…" button state (5–8 s at most), then goes to `/dispatch/work-order?id=`. If a draft already exists, it opens that draft.
- **The form** shows the copied facts (type, priority, reasons, hazards, location) as **read-only** chips at the top, followed by the editable fields. Fields in `edited_fields` show an "Edited" label, so the dispatcher knows refresh will keep them.
- **Save** is enabled only when something has changed. Leaving the page with unsaved changes asks for confirmation.
- **Approve** opens a short confirmation: "Approve and dispatch this work order? This can't be edited afterwards." It is disabled (with the reason shown) while the draft is stale, has unsaved changes, or a request is running.
- **Reject** opens a dialog asking for a reason.
- **Stale:** the `StaleBanner` appears above the form, for example "3 reports → 4 reports since this was drafted" (the incident summary compared with the saved copy), and Approve is disabled.
  - `INCIDENT_CHANGED` → "Refresh draft". Edited fields are kept, and a toast lists which fields were updated.
  - `INCIDENT_MERGED` → "This incident was merged into another. Reject this draft and draft from the merged incident." with a link.
  - `INCIDENT_CLOSED` → "Incident is closed. Reject this draft or reopen the incident."
- **Version conflict (409):** "Someone else changed this work order. Reload to see their changes." The dispatcher's unsaved text stays in the form so it can be copied.
- **After a decision:** `ApprovedSummary` shows "Approved by Sam at 14:20" or "Rejected by Sam: reason", and all inputs become read-only.

### Layout
| Width | Layout |
|---|---|
| 375 px | Single column: stale banner, facts (chips wrap), form fields full width, a sticky bottom bar with Save, Approve and Reject (each at least 44 px tall). Reject sits in an overflow menu to prevent mis-taps. |
| 768 px | Single column with a wider form. The bottom bar shows all three buttons. |
| 1440 px | Two columns: the form on the left (65%); on the right (35%), a sticky panel with the facts, the incident link and a small static map of the location. The decision bar sits at the bottom of the form. |

### States
| State | What shows |
|---|---|
| Drafting | The incident page button shows a spinner and "Drafting…". The draft endpoint always returns within the LLM timeout plus a margin, because the template fallback never waits. |
| Loading | Skeleton chips and skeleton fields. |
| Empty | Not applicable: a work order always has content. If there's no work order for the incident, the incident page shows only "Draft work order". |
| Not found (404) | "This work order doesn't exist." with a link back to the map. |
| Error | The API's `error.message` with "Retry". Edits already typed are kept. |
| Template fallback | `SourceBadge` reads "Template — AI drafting unavailable". This is informational, not an error. |
| Success | Toast "Work order approved" or "Work order rejected" (`aria-live="polite"`), then the read-only summary. |

### Accessibility
- Every input has a visible label. Counts of characters left are announced politely near each limit.
- `ListEditor` items can be added, removed and moved up or down with buttons (no drag-only controls). Each button's label names its item: "Remove 'chipper'".
- The stale banner uses `role="status"`. The 911 notice (when `people_in_danger`) is copied from Feature 7 into the work order page header.
- The reason Approve is disabled is linked to the button with `aria-describedby`, not just shown as a greyed-out button.
- The order of the buttons in the decision bar matches the visual order. Focus moves to the confirmation dialog and returns afterwards.
- `SourceBadge` uses text plus an icon, never color alone.

---

## Edge Cases

1. **The Gemini daily limit is used up, or the request times out.** The template description is used, `description_source = template`, and the draft is still created within the time limit.
2. **The LLM returns markdown, over 800 characters, or an empty string.** It fails the check, so the template is used, and the failure is logged together with the prompt version.
3. **The incident gains a report (a merge) after drafting.** The incident's version goes up, so the draft shows `is_stale` with `INCIDENT_CHANGED`. Approve returns 409 `WORK_ORDER_STALE` until it's refreshed.
4. **The incident is merged into another after drafting.** The draft is stale with `INCIDENT_MERGED`. Refresh returns 409 `INCIDENT_NOT_OPEN`. The dispatcher rejects it and drafts from the surviving incident.
5. **The incident is split after drafting.** The source incident's version goes up, so the draft is stale. A refresh rebuilds it from the remaining reports. The new incident has no work order.
6. **The incident changes between the dispatcher clicking Approve and the server committing.** Approve locks the incident row and checks its version inside the transaction, so it can't approve against a version that changed a moment ago.
7. **Two dispatchers edit the same draft.** The second save gets 409 `VERSION_CONFLICT`; the first save wins and nothing is merged silently.
8. **Two dispatchers click "Draft" for the same incident at the same moment.** The unique partial index lets only one insert succeed. The other catches the unique-index error and returns the existing draft with `created: false`.
9. **Approving an already approved order** (a double click or a retried request). It returns 409 `WORK_ORDER_NOT_DRAFT`, and the UI disables the button while the request runs.
10. **The incident has no location** (a landmark-only report before Feature 13). The draft is still created with `location: null`, a `location_note` from the hint, and a "Location needs confirming" safety note.
11. **Downed line plus road blocked.** The hazard overrides are applied in order, duplicate notes are removed, and the crew is `utility_liaison`. Both "Treat line as live" and traffic control appear.
12. **`people_in_danger` on any report.** The 911 notice shows on the work order page. Drafting is still allowed, because this is a non-emergency follow-up.
13. **A refresh after the dispatcher edited `equipment`.** `equipment` is kept as edited, and only the fields that weren't edited are rebuilt.
14. **The LLM text contains a fact not in the input** (for example an invented street). This can't be fully prevented: the badge says "AI-drafted — check before approving", the prompt forbids new facts, and approval needs a person. Feature 9 may add a check that numbers and street names in the text appear in the input.

---

## Testing Criteria

### Happy path
- Drafting an open incident creates a `draft` with every structured field copied, rule-based crew and equipment, and a `work_order_drafted` event, without changing the incident's version.
- With the LLM mocked to succeed: `description_source = llm`, with the model and prompt version recorded. With it mocked to fail or time out: `template`, and the template text is filled in correctly.
- `WORK_ORDER_USE_LLM=false` always uses the template.
- An update changes the fields, adds to `edited_fields` and raises `version`.
- Approving a fresh draft sets the decision fields and writes `work_order_approved`; any later change returns 409 `WORK_ORDER_NOT_DRAFT`.
- Rejecting with a reason sets `rejection_reason`, and a new draft can then be created for the incident.
- Rule table tests: each damage type, plus each hazard override and their combinations (for example `downed_line` with `road_blocked`), produce the expected crew, equipment and notes, with no duplicates.
- Frontend: the form renders read-only facts and editable fields; Approve is disabled when stale or unsaved, with a stated reason; a 409 shows the conflict message and keeps the input; the stale banner shows the right action for each reason.

### Edge cases
- After a merge raises the incident's version: `is_stale = true` and approve returns 409 `WORK_ORDER_STALE`; after refresh, approve succeeds.
- A refresh keeps the edited fields and rebuilds the others.
- Merged incident: the stale reason is `INCIDENT_MERGED` and refresh returns 409.
- Concurrent drafting: two threads draft the same incident, giving one row and `created` true once and false once.
- Concurrent approving: an approval racing an incident merge either approves before the merge commits or returns 409. It never approves against a stale version (checked with a lock-ordering test).
- A stale `version` on update, approve or reject returns 409 `VERSION_CONFLICT`.
- LLM output over 800 characters or containing markdown falls back to the template.
- Every endpoint returns 401 without a session; drafting for a missing incident returns 404.

---

## Dependencies

- Feature 1: schema conventions and the `update_updated_at()` trigger.
- Feature 3: the extraction fields (`hazards`, `summary`, `location_hint`, `people_in_danger`) and the shared LLM client with the Gemini → Ollama fallback.
- Feature 4: the dispatcher session (`display_name` → `decided_by`), the stream and the API client.
- Feature 6: `priority` and `priority_reasons`.
- Feature 7: `incidents.version`, the incident page header, and the `INCIDENT_NOT_OPEN` behavior for merged and closed incidents.
- Feature 9 may add an eval for description accuracy (no invented facts).

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (draft in 5 seconds or less, stale drafts can't be approved, approval is the only dispatch)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] New `work_orders` table with id, created_at, updated_at (trigger) and deleted_at
- [x] Column types correct (UUID, TEXT, INTEGER, JSONB, geography, TIMESTAMPTZ), with CHECKs for status and the decision fields
- [x] Soft delete defined (`deleted_at`, used only for clearing test data; decisions are never deleted)
- [x] Endpoints follow `/api/v1`, use GET with query parameters and POST for actions, no path parameters, and snake_case JSON with examples
- [x] Frontend Changes section with files, types, components, API client, states, layouts and accessibility
- [x] 14 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed

---

## Decisions made without asking

- **Drafting:** structured fields from fixed rules plus an LLM-written description with a template fallback. Alternative: the LLM drafts the whole order. Why: crew, equipment and safety notes must be predictable and testable, and only the free text benefits from the LLM.
- **The LLM sees only structured fields and summaries,** not raw report text. Alternative: give it the full reports. Why: fewer made-up facts, a smaller prompt, and resident text isn't passed along again.
- **Crew and safety rules live in YAML config.** Alternative: hard-coded in Python. Why: matches how the priority rules are stored, and they can be tested and adjusted without code changes.
- **Staleness is worked out from `incident_version`**, not stored as a flag. Alternative: the merge engine marks drafts stale. Why: no coupling between Features 5 and 7 and this feature, and it can never drift out of sync.
- **Refresh keeps hand-edited fields** (`edited_fields`). Alternative: rebuild everything. Why: the dispatcher's edits must never be lost silently.
- **Stale drafts can be rejected but not approved.** Alternative: approve anyway with a warning. Why: the scope's core rule is that a person approves what is actually true now.
- **Work order events don't raise `incidents.version`.** Alternative: every event raises it. Why: otherwise drafting an order would immediately make it stale.
- **One active draft per incident,** enforced by a unique partial index. Alternative: several drafts. Why: avoids two people approving duplicate orders.
- **Approval doesn't close the incident.** Alternative: close it automatically. Why: approval means a crew is being sent, not that the work is done.
- **`decided_by` is the session display name.** Alternative: anonymous. Why: an approval record needs a name, and there are no accounts.

## Open questions for the user

- **Crew types and equipment** in `work_order_rules.yaml` are invented placeholders. Do you want to base them on a real town's public works categories for realism?
- **Should approval close the incident automatically** for the demo (one fewer click), or stay separate as specified?
- **Flag, a contract addition:** `work_order_drafted`, `work_order_approved` and `work_order_rejected` event kinds (the contracts allow `work_order_*`), and the rule that they don't raise `incidents.version`. Feature 7's version logic must exclude them.

---

## Open questions resolved (2026-12-22)

The user accepted the defaults. See `_shared-contracts.md` → *User decisions*.

- D4: approving a work order doesn't close the incident.
- D8: the crew and equipment categories as written (demo values).
