# Plan: work-order

> **D14 (2026-12-24): cut from this plan** — the stale banner's per-fact list (it shows the report-count change when there is one, otherwise "The incident changed since 14:12.") and the "Kept your version — check it still matches" markers (the rule that unsaved changes block Refresh stays). The refresh toast still names updated and kept fields. Everything else stands.

**Spec**: .planning/specs/work-order.md
**Design**: .planning/design/screens/work-order.md (approved; its "Spec and contract changes" bind)
**Epic**: disaster-damage-triage (Feature 8)
**Created**: 2026-12-24
**Status**: draft
**Mode**: full stack. Built after Feature 7 (D13); it needs 7's incident page, its detail payload and its version checks.

> **Reconciled with the code and contracts.** Where this note and the spec differ, this note wins.
> 1. **Ollama is cut (D12).** The description comes from Gemini or the template only. There is no fallback model.
> 2. **The shared Gemini budget.** A draft or refresh calls Gemini only when all of these hold:
>    - `WORK_ORDER_USE_LLM` is true and `GEMINI_API_KEY` is set;
>    - extraction isn't paused (`ExtractionPauseRepository.current()`, for either reason). This is the design's change 1;
>    - the existing `BudgetGuard` allows the call.
>
>    For that last check the guard uses the same `GEMINI_RPM`, and a daily limit of `GEMINI_DAILY_REQUEST_BUDGET − WORK_ORDER_LLM_RESERVE`, so a work order never spends the last calls that reports need. Otherwise it uses the template at once and never waits.
>
>    The guard counts calls from the database, and today it only sums `report_extractions.gemini_calls`. So every work-order call is written to a new append-only table, `work_order_llm_calls`, and `GeminiUsageRepository.usage` sums both. Without that, work-order calls would be invisible to the budget.
> 3. **Hazards are combined the way ranking combines them.** The draft uses `PriorityRepository.member_facts` and `build_facts`, so a flag is true when any *confident* member reports it, and the deepest water wins. Low-confidence members add no hazards (R13, D9). The spec's wording, "true if any report says true", would let a doubtful run (the deer photo) put hazards on the order that the ranking ignores. The LLM likewise gets only confident members' summaries.
> 4. **Validation errors are 422 `VALIDATION_ERROR`** (contracts). This covers unknown update fields, a missing reject reason and over-limit fields. The spec says 400. Unknown `crew_type` values and duplicate list items are also 422 `VALIDATION_ERROR`, with `details`.
> 5. **Schema additions from the design:**
>    - `drafted_at` (when the order was drafted or last refreshed; design change 5);
>    - `incident_report_count` (the drafted report count, for "3 reports → 4 reports"; changes 6 and 8).
>
>    The stored `priority`, `hazards` and `location` already are the drafted copy.
> 6. **`updated_at` is `NOT NULL DEFAULT now()`**, like every other table here. The spec has it nullable. Responses therefore never send `updated_at: null`.
> 7. **Response shapes.** Every endpoint returns the read shape, `{ work_order, incident, crew_options }`, so the client can put any response straight into the `['workOrder', id]` cache.
>    - `draft` adds `created`.
>    - `refresh` adds `changes: { updated: [...], kept: [...] }` for the design's toast ("updated: description, hazards. Kept your edits to: location note").
>    - `incident` is the current summary: `id`, `status`, `version`, `merged_into_id`, `report_count`, `priority`, `hazards`, `location`, `people_in_danger`. The stale banner compares it with the drafted copy (change 8).
>    - `crew_options` (`[{value, label}]`) comes from the rules file, so the crew select and the server's check share one list.
> 8. **Unclassified incidents can be drafted.** The rules file gets an `unclassified` entry: crew `assessment_crew`, cones, and "Damage type not confirmed — assess before starting work." The spec only covers the four types. Without the entry, a NULL-type incident (D9) could never get an order, and the dispatcher has no way to set a type.
> 9. **No location (edge 10).** The rules file's `no_location` block adds the "Location needs confirming" note, so it's data, not code. The spec only mentions it in edge 10.
> 10. **"Draft another" after approval.** The design offers no new draft while an approved order matches the incident's current version. `draft` enforces this with 409 `WORK_ORDER_ALREADY_APPROVED`, and the slot payload carries `can_draft`. Once the incident changes (a reopen, merge or split bumps `incidents.version`), drafting is allowed again. That's spec requirement 10's "several approved orders over time".
> 11. **No Gemini call while holding a lock.** The spec's 8 s timeout would otherwise hold the incident row. Draft and refresh:
>     1. read the incident's version first, then its facts, with no lock;
>     2. write the description outside any transaction;
>     3. take the row lock to write.
>
>     The order stores the version its facts were read at. If a merge lands during the model call, the new draft is simply stale at once (`INCIDENT_CHANGED`), which is true and safe. If the incident closed or merged meanwhile, the write returns 409 `INCIDENT_NOT_OPEN`. Reading the version *before* the facts means a race can only make a draft look stale when it isn't, never the reverse.
> 12. **Lock order (R1 step 2 only; work-order actions never take the type lock).**
>     - **Approve and refresh:** the incident row `FOR UPDATE`, then the work order row `FOR UPDATE`.
>     - **Draft:** the incident row only.
>     - **Update and reject:** the work order row only. A stale draft can still be rejected, and these never touch the incident.
>
>     Nothing locks a work order and then an incident, and placement, split and undo never lock work orders, so no cycle is possible.
> 13. **Work-order events never bump `incidents.version`** and never call `recalculate` or priority. They do go through the stream (it follows every `incident_events` row), so the incident page slot updates live.
> 14. **Spec frontend changes the design overrides:**
>     - The slot replaces the header button. `WorkOrderSlot` sits at the top of Feature 7's right column, and `IncidentHeader` isn't touched.
>     - Approve is `aria-disabled`.
>     - Reject is its own row on mobile, not in an overflow menu.
>     - The static map and print view are cut.
>     - `ApprovedSummary` is `DecidedSummary`, which covers approved and rejected.
>     - The work order list page stays cut (week-4 plan).
> 15. **`work_orders.version` starts at 0**, as the spec says. Incidents start at 1 (R13), but nothing compares the two.

The spec, `_shared-contracts.md` (R1, R4, R10, R12, R13, D4, D8, D9, D12, D13) and the design are binding.

This plan builds on the code as of `cad0b36` plus Feature 7:
- `IncidentRepository.lock_incidents` and `insert_event`;
- `PriorityRepository.member_facts` and `app.priority.facts.build_facts`;
- `BudgetGuard` and `GeminiUsageRepository`;
- `ExtractionPauseRepository`;
- `GeminiVisionModel`, `make_client` and `ModelError`;
- `FakeVisionModel` in `tests/extraction/fakes.py`;
- `seed_incident` and `ReportSpec` in `tests/factories.py`;
- `require_dispatcher` and `DispatcherSession.display_name`.

---

## Interfaces

### Endpoints (all need the dispatcher session; RPC style, snake_case)
| Endpoint | Body or query | Success | Errors |
|---|---|---|---|
| `POST /api/v1/work-order/draft` | `{incident_id}` | 200 `{created, work_order, incident, crew_options}` | 404 `INCIDENT_NOT_FOUND`, 409 `INCIDENT_NOT_OPEN`, 409 `WORK_ORDER_ALREADY_APPROVED` |
| `GET /api/v1/work-order?id=` | | 200 `{work_order, incident, crew_options}` | 404 `WORK_ORDER_NOT_FOUND` |
| `POST /api/v1/work-order/update` | `{id, version, title?, description?, location_note?, crew_type?, equipment?, safety_notes?, dispatcher_notes?}` | 200 read shape | 409 `VERSION_CONFLICT`, 409 `WORK_ORDER_NOT_DRAFT`, 404, 422 |
| `POST /api/v1/work-order/refresh` | `{id, version}` | 200 read shape + `changes` | 409 `VERSION_CONFLICT`, `WORK_ORDER_NOT_DRAFT`, `INCIDENT_NOT_OPEN`; 404 |
| `POST /api/v1/work-order/approve` | `{id, version}` | 200 read shape | 409 `WORK_ORDER_NOT_DRAFT`, `VERSION_CONFLICT`, `WORK_ORDER_STALE` (details: `stale_reason`); 404 |
| `POST /api/v1/work-order/reject` | `{id, version, reason}` (1–500) | 200 read shape | 409 `WORK_ORDER_NOT_DRAFT`, `VERSION_CONFLICT`; 404; 422 |

`work_order` is the spec's shape plus these fields:
- `drafted_at`;
- `incident_report_count`;
- `stale_reason` (computed on read);
- `merged_into_id`, set only when `stale_reason` is `INCIDENT_MERGED`.

The approve checks run in this order: not a draft, then the version, then staleness. A double-click therefore gets `WORK_ORDER_NOT_DRAFT` (edge 9).

### `work_order` in Feature 7's detail payload (agreed with `plan-incident`, 2026-12-24)
Feature 7 owns the types and the mount point. Feature 8 supplies the data:
- **Domain type:** `WorkOrderSummary` in `app/domain/incident_detail.py`.
- **Response model:** `WorkOrderSummaryResponse` in `app/api/schemas/incident_detail.py`.
- **Reader:** the protocol `WorkOrderSummaryReader.summary_for(session, incident_id) -> WorkOrderSummary | None`, in `app/managers/incident_detail_manager.py`. `IncidentDetail.work_order: WorkOrderSummary | None` lives in `app/domain/incident_detail.py`. Feature 7 wires `NoWorkOrders` (always None) in `app/api/deps.py`, and task 22 swaps in Feature 8's reader with one line.

```json
"work_order": null | {
  "id": "w1…", "status": "draft|approved|rejected",
  "is_stale": false, "stale_reason": null,
  "drafted_at": "…Z", "decided_by": null, "decided_at": null, "rejection_reason": null,
  "description_source": "llm|template",
  "can_draft": false
}
```
- **Which order:** the newest non-deleted order by `created_at`, then `id` DESC. Only one draft can exist at a time, so this is the active draft whenever there is one.
- **`can_draft`:** true when the incident is `open`, has no active draft, and has no approved order whose `incident_version` equals the incident's `version`. The reader reads the incident's status and version itself, so it can also compute `is_stale`.
- **TS type:** `WorkOrderSummary` in `frontend/src/types/incident.ts`, with `canDraft` and `descriptionSource: 'llm' | 'template'`.

### Events (`incident_events`, `actor = dispatcher`; the kinds exist since 0003)
| Kind | Evidence |
|---|---|
| `work_order_drafted` | `work_order_id`, `actor_name`, `description_source` |
| `work_order_approved` | `work_order_id`, `actor_name`, `incident_version` |
| `work_order_rejected` | `work_order_id`, `actor_name`, `reason` |

Refresh and update write no event (the spec defines none). A second dispatcher sees their change through `VERSION_CONFLICT`.

---

## Architecture

| Component | Location | New or changed |
|---|---|---|
| Enums | `app/domain/enums.py` | changed: `WorkOrderStatus` (`draft`, `approved`, `rejected`), `DescriptionSource` (`llm`, `template`), `LlmCallOutcome` (`succeeded`, `model_error`, `invalid_output`), each mirrored by a CHECK |
| Error codes | `app/domain/error_codes.py` | changed: `WORK_ORDER_NOT_FOUND`, `WORK_ORDER_NOT_DRAFT`, `WORK_ORDER_STALE`, `WORK_ORDER_ALREADY_APPROVED` (`INCIDENT_*`, `VERSION_CONFLICT` exist) |
| Domain types | `app/domain/work_orders.py` | new (pure): `StaleReason`, `Staleness`, `IncidentNow`, `StructuredFields`, `DescriptionResult`, `WorkOrderRecord`, `WorkOrderView`, `DraftOutcome`, `RefreshChanges`, `EDITABLE_FIELDS`, the limits (120 / 2000 / 300 / 20×120 / 1000 / reason 500) |
| Migration | `migrations/versions/0009_work_orders.py` | new: `work_orders`, `work_order_llm_calls` (`down_revision = "0008"`, Feature 7's closed_reason CHECK) |
| ORM | `app/models/work_orders.py`, `app/models/__init__.py` | new and changed |
| Settings | `app/config.py` | changed: `work_order_use_llm=True`, `work_order_llm_timeout_s=8`, `work_order_llm_reserve=20` (must be below `gemini_daily_request_budget`), `work_order_prompt_version="wo-v1"`, `work_order_rules_path` (packaged default, like `priority_rules_path`) |
| Crew rules | `app/work_orders/rules.yaml`, `app/work_orders/rules.py` | new: schema, `load_work_order_rules(path)`, `WorkOrderRulesError`, `crew_plan(rules, damage_type, hazards, has_location) -> CrewPlan` |
| Structured fields | `app/work_orders/build.py` | new (pure): `build_structured(snapshot, members, rules, min_confidence) -> StructuredFields`, `template_description(fields) -> str` |
| Staleness and diffs | `app/work_orders/stale.py` | new (pure): `staleness(record, incident_now) -> Staleness`, `refresh_changes(old, new, edited) -> RefreshChanges`, `can_draft(...)` |
| Description | `app/work_orders/description.py`, `app/work_orders/prompts/wo-v1.md` | new: pinned prompt (SHA-256, as `app.extraction.prompts` does), `render_request`, `check_output`, `llm_allowed(...)`, `DescriptionWriter(model: VisionModel \| None, prompt)` |
| Usage | `app/repositories/gemini_usage_repository.py` | changed: sums `report_extractions` and `work_order_llm_calls` |
| Repository | `app/repositories/work_order_repository.py` | new |
| Manager | `app/managers/work_order_manager.py` | new: `WorkOrderManager` (draft, read, update, refresh, approve, reject) |
| API | `app/api/schemas/work_orders.py`, `app/api/routers/work_orders.py`, `app/api/deps.py`, `app/main.py` | new and changed; rules checked in `create_app` |
| Frontend | `frontend/src/{types,api,lib,hooks,components/workOrder,routes/dispatch}/…` | new; see phase 6 |

**Layering:**
- `app/work_orders/` is pure: no session, no SQL. `description.py` takes a `VisionModel`, and tests pass `FakeVisionModel`.
- The repository holds the SQL.
- The manager owns transactions, locks and commits, like `IntakeManager`, since it runs per request.
- The router only maps to and from schemas.
- `tests/test_layer_imports.py` gets the pure modules added to its list (task 7).

---

## Data model (migration 0009)

### `work_orders`
These are the spec's columns, with:
- `drafted_at TIMESTAMPTZ NOT NULL DEFAULT now()`;
- `incident_report_count INTEGER NOT NULL`;
- `updated_at TIMESTAMPTZ NOT NULL DEFAULT now()` with `trg_work_orders_updated_at`.

| Constraint | Expression |
|---|---|
| `ck_work_orders_status` | `status IN ('draft','approved','rejected')` |
| `ck_work_orders_description_source` | `description_source IN ('llm','template')` |
| `ck_work_orders_llm_fields` | `(description_source = 'llm') = (description_model IS NOT NULL AND prompt_version IS NOT NULL)` |
| `ck_work_orders_decision` | `(status = 'draft' AND decided_by IS NULL AND decided_at IS NULL) OR (status <> 'draft' AND decided_by IS NOT NULL AND decided_at IS NOT NULL)` |
| `ck_work_orders_rejection_reason` | `(status = 'rejected') = (rejection_reason IS NOT NULL)` |
| `ck_work_orders_damage_type` | NULL or one of the four (same as incidents) |
| `ck_work_orders_lists` | `jsonb_typeof(equipment) = 'array' AND jsonb_typeof(safety_notes) = 'array' AND jsonb_typeof(edited_fields) = 'array' AND jsonb_typeof(priority_reasons) = 'array' AND jsonb_typeof(hazards) = 'object'` |

Indexes:
- the spec's three: `idx_work_orders_incident_id_draft_unique` (unique, `WHERE status = 'draft' AND deleted_at IS NULL`), `idx_work_orders_incident_id` (`incident_id, created_at DESC`, active), `idx_work_orders_status` (`status, updated_at DESC`, active);
- plus `idx_work_orders_deleted` (`WHERE deleted_at IS NOT NULL`), as on every table.

### `work_order_llm_calls` (append-only; counts against the Gemini budget)
| Column | Type |
|---|---|
| id | UUID PK `uuid_generate_v4()` |
| incident_id | UUID NOT NULL |
| work_order_id | UUID (NULL for a draft's call, which happens before the row exists) |
| model | TEXT NOT NULL |
| prompt_version | TEXT NOT NULL |
| outcome | TEXT NOT NULL, `ck_work_order_llm_calls_outcome IN ('succeeded','model_error','invalid_output')` |
| gemini_calls | INTEGER NOT NULL DEFAULT 1, `ck_… >= 0` |
| error | TEXT (the error code or check failure; never the prompt or model text) |
| created_at, updated_at (trigger), deleted_at | standard |

Indexes:
- `idx_work_order_llm_calls_created_at` on `created_at` `WHERE gemini_calls > 0`, for the usage sums;
- `idx_work_order_llm_calls_deleted`.

No foreign keys, no cascades, and `uuid_generate_v4()` (SCHEMA rules). The migration copies its constants and imports nothing from `app` (`test_migration_imports.py`).

---

## Algorithm notes

1. **Draft** (`WorkOrderManager.draft(session, incident_id, actor_name)`):
   1. **Read (one transaction, no locks):**
      - Load the incident snapshot. It's missing → 404. It's not open → 409 `INCIDENT_NOT_OPEN`.
      - An active draft exists → return it with `created: false`.
      - An approved order exists at the current version → 409 `WORK_ORDER_ALREADY_APPROVED`.
      - Read `member_facts`, then `build_structured`.
      - Read the pause and the usage, then `llm_allowed`.
      - End the transaction (`session.rollback()`), so no snapshot stays open during the call.
   2. **Describe (no transaction):** `DescriptionWriter.write(fields, summaries, allowed)`.
      - If a call was made, insert a `work_order_llm_calls` row and commit it at once, so a later 409 can't roll the call off the budget.
      - The template never raises.
   3. **Write:**
      - `lock_incidents([id])`, then re-check that it's open (409 if not).
      - `INSERT … ON CONFLICT (incident_id) WHERE status = 'draft' AND deleted_at IS NULL DO NOTHING RETURNING id`.
        - Nothing returned → a concurrent draft won (edge 8). Commit, and return that draft with `created: false`.
        - Otherwise insert the `work_order_drafted` event (no version bump) and commit.
      - `incident_version` is the version read in step 1.
2. **Refresh:**
   1. Read the order. It's not a draft → 409 `WORK_ORDER_NOT_DRAFT`. The version differs → `VERSION_CONFLICT`.
   2. Read the incident. It's not open → 409 `INCIDENT_NOT_OPEN`.
   3. Build the fields, then end the transaction.
   4. Write the description only when `description` isn't in `edited_fields`. Otherwise no model call.
   5. **Write phase:**
      - lock the incident, then the order;
      - re-check that the order is a draft, its version and that the incident is open;
      - write every rebuildable field not in `edited_fields`, plus `incident_version`, `incident_report_count`, `drafted_at = now()` and `version + 1`;
      - commit.
   6. The response's `changes` come from `refresh_changes`.
   - **Rebuildable fields:** title, description (with its source, model and prompt), location_note, crew_type, equipment, safety_notes, damage_type, priority, priority_reasons, hazards, location, radius_m.
   - **Never rebuilt:** `dispatcher_notes`, `edited_fields`.
3. **Update:**
   - Lock the order row. Check it's a draft, then check the version.
   - Validate `crew_type` against the rules and reject duplicate list items (422).
   - Write the given fields. Add each one whose value actually changed to `edited_fields` (keeping order, no repeats). Bump the version and commit.
   - Sending the current value unchanged edits nothing, but still bumps the version.
4. **Approve:**
   - Lock the incident, then the order.
   - Check it's a draft, then the version, then `staleness(record, locked incident)`; stale → 409 `WORK_ORDER_STALE` with `details=[{field: "stale_reason", message: <reason>}]`.
   - Set `status`, `decided_by` (the session's `display_name`) and `decided_at = now()`. Bump the version, insert the event, commit.
   - This doesn't close the incident (D4).
5. **Reject:** lock the order, check it's a draft, then the version. Set the decision fields and `rejection_reason`, insert the event, commit. A stale draft can be rejected.
6. **Staleness** (pure; only drafts can be stale):
   - The incident is missing or soft-deleted, or `closed` → `INCIDENT_CLOSED`.
   - `merged` → `INCIDENT_MERGED` (with `merged_into_id`).
   - Version differs → `INCIDENT_CHANGED`.
   - Otherwise null.
7. **Structured fields** (pure, `build.py`):
   - **Hazards:** from `build_facts` (`hazard_counts > 0`, `worst_water_depth`).
   - **`location_note`:** the most common non-empty `location_hint` among confident members, ties going to the earliest `received_at`. It's cut to 300 characters, and it's NULL when there's none.
   - **Title:** `"{Type label} — {location_note or 'location to confirm'} ({n} report(s))"`. The note part is trimmed so the whole fits 120. The type label for NULL is "Unclassified damage".
   - **Location and radius:** the incident's cached `centroid` and `radius_m`. Locations are never read from `reports` directly (R4).
   - **`crew_plan`:**
     - start from the type's entry (or `unclassified`);
     - apply `hazard_overrides` in file order for each true flag (`road_blocked`, `live_wire`, …) and for `water_depth_<depth>`;
     - then `no_location` when there's no centroid;
     - the last `crew_type` override wins;
     - equipment and notes are de-duplicated, keeping first occurrence;
     - the lists are capped at 20 items.
8. **Template:**
   - The spec's sentence, with `{damage_label} reported at {location_note or 'the marked location'} ({n} report(s), priority {p or 'not ranked yet'}).`;
   - then a hazard sentence ("Hazards: road blocked, live wire." or "No hazards were reported.");
   - "Bring: a, b and c.";
   - and the first safety note.
   - It's clipped to 2000 characters (never reached in practice).
9. **LLM description:**
   - **The request:** `system` is the prompt file. `user` is a JSON block of the structured fields (type, priority, reasons, hazards, location note, crew, equipment, safety notes, report count) and the confident summaries. Never the raw report text, which the model never sees. `response_schema` is `{description: string}`, and there's no photo.
   - **`check_output`** rejects any of these:
     - JSON that doesn't parse, or a missing key;
     - empty after trimming;
     - more than 800 characters;
     - markdown: a line starting with `#`, `-`, `*`, `>`, `1.` or a pipe; any of `**`, `__` or a backtick; a `[x](y)` link;
     - a blank line, which would be more than one paragraph.
   - **On failure:**
     - A `ModelError` (timeout, 429, 5xx, safety) or a failed check → the template.
     - The call is recorded with outcome `model_error` or `invalid_output`.
     - It's logged at WARNING with the prompt version, the incident ID and the error code. Model text is never logged.
   - The sentence count isn't checked: the prompt asks for 2–4, and the person checking is the guard (edge 14).
10. **`llm_allowed`** (pure) is true only when all of these hold:
    - `use_llm`;
    - a model is configured;
    - extraction isn't paused;
    - `BudgetGuard(daily_budget = budget − reserve, rpm).check(usage).allowed`.

    The deps build `DescriptionWriter(model=None)` when the key is missing or `WORK_ORDER_USE_LLM=false`. Evals, CI and the storm therefore always get the template, and the storm's api already runs without a key.

---

## Tasks

Write the test first in every task. Backend paths are relative to `backend/`, frontend paths to `frontend/src/`. One commit per task.

### Phase 1: schema and settings

| # | Task | Files | Test |
|---|---|---|---|
| 1 | Enums `WorkOrderStatus`, `DescriptionSource`, `LlmCallOutcome`, and the four error codes | `app/domain/enums.py`, `app/domain/error_codes.py`, `tests/test_enums.py` | Each enum's values equal the CHECK lists in the task 2 migration (parsed from the migration text, as `test_enums.py` already does for the others) |
| 2 | Migration 0009 (`down_revision` 0008, Feature 7's): both tables, checks, indexes, triggers | `migrations/versions/0009_work_orders.py`, `tests/test_schema_work_orders.py` | Upgrade and downgrade run. These each raise `IntegrityError`: a second active draft for one incident; `approved` without `decided_by`; `rejected` without a reason; a `draft` with a reason; `llm` without a model; `equipment = '{}'`; `outcome = 'x'`; `gemini_calls = -1`. Allowed: a second draft once the first is rejected; two approved orders. The `updated_at` trigger fires. Defaults: `version` 0, `drafted_at` now, lists `[]` |
| 3 | ORM models `WorkOrder` and `WorkOrderLlmCall`, registered on `Base.metadata` | `app/models/work_orders.py`, `app/models/__init__.py` | The existing `tests/test_model_drift.py` passes unchanged (columns, defaults, index columns, CHECK text, partial-index WHERE text) |
| 4 | Settings: `work_order_use_llm`, `work_order_llm_timeout_s` (positive, default 8), `work_order_llm_reserve` (≥ 0, below the daily budget), `work_order_prompt_version`, `work_order_rules_path` | `app/config.py`, `tests/test_config_work_orders.py` | The defaults. `WORK_ORDER_USE_LLM=false` parses. A reserve of 200 with a budget of 200 is rejected, naming both settings. The default rules path exists |

### Phase 2: pure logic (no database)

| # | Task | Files | Test |
|---|---|---|---|
| 5 | Rules schema and loader: per-type entries (all four required, plus `unclassified`), `crew_types` (value → label; every referenced crew must be listed), `hazard_overrides` (keys limited to `HAZARD_FLAGS` and `water_depth_shallow`/`water_depth_deep`), `no_location`. Items are 1–120 characters. `extra="forbid"`. `WorkOrderRulesError` names the file and field, like `load_rules` | `app/work_orders/__init__.py`, `app/work_orders/rules.py`, `tests/work_orders/test_rules_schema.py` (+ `tests/work_orders/__init__.py`) | A missing type, an unknown override key, a crew not in `crew_types`, an empty item, not a mapping, a missing file and bad YAML → each raises with the field in the message. A minimal valid file loads |
| 6 | The packaged `rules.yaml` (the spec's values, D8, plus `crew_types` labels, `unclassified` and `no_location`) and `crew_plan` | `app/work_orders/rules.yaml`, `app/work_orders/rules.py`, `tests/work_orders/test_crew_plan.py` | Table-driven over the packaged file: each type alone; `road_blocked`, `live_wire` and `water_depth_deep` each alone; `downed_line` + `road_blocked` → `utility_liaison`, both "Treat line as live" and traffic control, no duplicates (edge 11); `fallen_tree` + `live_wire` → `utility_liaison`, and the live-line note appears once; no location → "Location needs confirming"; unclassified → `assessment_crew`; the file order of overrides is kept |
| 7 | Domain types and `build_structured` + `template_description` | `app/domain/work_orders.py`, `app/work_orders/build.py`, `tests/work_orders/test_build.py` | Three confident members (one `road_blocked`, one with `water_depth: shallow`, one `deep`) → road blocked, deep. A low-confidence member's `live_wire` is ignored. A failed member counts in the report count only. The title is "Fallen tree — near the school on Maple (3 reports)"; one report reads "(1 report)"; a 400-character hint yields a 120-character title and a 300-character note. The most common hint wins, and a tie goes to the earliest. NULL type → "Unclassified damage". The template fills every slot, and "priority not ranked yet" when NULL. Also adds `app/work_orders/build.py` and `stale.py` to `PURE_*` in `tests/test_layer_imports.py` (fourth file allowed: a one-line list edit) |
| 8 | `staleness`, `refresh_changes`, `can_draft` | `app/work_orders/stale.py`, `tests/work_orders/test_stale.py` | Same version, open → null. Version +1 → `INCIDENT_CHANGED`. Merged → `INCIDENT_MERGED` with the ID. Closed → `INCIDENT_CLOSED`. Incident missing → `INCIDENT_CLOSED`. Approved or rejected orders are never stale. `refresh_changes` lists only fields whose values differ, and puts edited ones in `kept`. `can_draft` is false with an active draft, false with an approved order at the same version, true after the version moves, and false when the incident isn't open |
| 9 | Description: the pinned `wo-v1` prompt, `render_request`, `check_output`, `llm_allowed`, `DescriptionWriter` | `app/work_orders/description.py`, `app/work_orders/prompts/wo-v1.md`, `tests/work_orders/test_description.py` | With `FakeVisionModel`: valid JSON → `llm` with the model and `wo-v1`. These each fall back to the template, with the outcome recorded on the result (edge 2): markdown, 801 characters, an empty string, a blank-line second paragraph, bad JSON, `ModelUnavailable` (timeout) and `ModelRateLimited` (edge 1). With `allowed=False` or `model=None` → template, and the fake is never called. The request's `user` text contains the summaries and none of the report text given to the builder. A changed prompt file with an unchanged hash raises at load. `llm_allowed` is false for: `use_llm` false, no model, paused (either reason), and usage at budget − reserve. It's true one call below |

### Phase 3: repositories (real Postgres)

| # | Task | Files | Test |
|---|---|---|---|
| 10 | `GeminiUsageRepository.usage` sums `work_order_llm_calls` too. Plus a factory `make_work_order_llm_call` | `app/repositories/gemini_usage_repository.py`, `tests/test_gemini_usage_repository.py`, `tests/factories.py` | Two extraction calls and one work-order call today → `calls_today = 3`. One in the last minute → counted, and `oldest_call_in_last_minute` is the oldest across both tables. Rows with 0 calls and soft-deleted rows aren't counted. The existing tests are unchanged and green |
| 11 | `WorkOrderRepository` reads and inserts: `insert_draft(...) -> UUID \| None` (`ON CONFLICT … DO NOTHING`), `by_id`, `active_draft_for(incident_id)`, `latest_decided_for`, `approved_at_version(incident_id, version)`, `lock(id)`, `record_llm_call(...)`, `incident_snapshot(incident_id) -> IncidentNow-without-facts` (status, version, `merged_into_id`, `report_count`, priority, reasons, centroid lon/lat, radius). Plus a factory `make_work_order` | `app/repositories/work_order_repository.py`, `tests/test_work_order_repository.py`, `tests/factories.py` | A second `insert_draft` for the same incident returns None and leaves one row. After a reject, a new draft inserts. Soft-deleted orders are invisible to every read. `lock` takes `FOR UPDATE` (a second session's `NOWAIT` raises). The centroid round-trips to 1e-6. `record_llm_call` stores no text beyond the error code |
| 12 | `WorkOrderRepository` writes: `apply_update(id, fields, edited)`, `apply_refresh(id, fields, incident_version, report_count)`, `decide(id, status, actor, reason)`, all bumping the version and returning the record; `slot_for(incident_id)` (the active draft, else the newest decided) | `app/repositories/work_order_repository.py`, `tests/test_work_order_repository_writes.py` | `apply_update` sets only the given columns. `apply_refresh` leaves `dispatcher_notes` and `edited_fields` alone and moves `drafted_at`. `decide` satisfies the CHECKs for both outcomes. Every write increments `version` by exactly 1. `slot_for` prefers the draft over a newer rejected order |

### Phase 4: the manager

`WorkOrderManager(rules, writer, guard, settings)`. Its methods take the request session and commit. Tests use `seed_incident`, the real repositories, and `DescriptionWriter` with `FakeVisionModel` or `model=None`.

| # | Task | Files | Test |
|---|---|---|---|
| 13 | `draft` (algorithm note 1) and `read` | `app/managers/work_order_manager.py`, `tests/test_work_order_manager_draft.py` | **Happy path:** a draft is created with every copied field, the rule crew and a `work_order_drafted` event; `incidents.version` is unchanged; `read` returns `is_stale: false`. **Existing draft:** returned with `created: false`, no new event, the fake not called. **Not found:** 404. **Closed or merged:** 409 `INCIDENT_NOT_OPEN`. **Approved at the current version:** 409 `WORK_ORDER_ALREADY_APPROVED`; after a bump it's allowed. **LLM:** with the fake succeeding → `llm`, and one `work_order_llm_calls` row. With it raising → `template`, and the row has `model_error` (edge 1). Paused for `daily_budget` → template, the fake not called, no row. Usage at budget − reserve → the same. **Unclassified:** an unclassified incident drafts with `assessment_crew`. **No centroid:** the "Location needs confirming" note (edge 10). **`people_in_danger`:** drafting is allowed, and `read`'s incident has `people_in_danger: true` (edge 12). **Merge during the call:** a fake model whose callable bumps the incident's version in its own session → the stored draft is immediately `INCIDENT_CHANGED`. **Close during the call:** → 409, with the call row still committed |
| 14 | `update` | `app/managers/work_order_manager.py`, `tests/test_work_order_manager_update.py` | Changes `description` and `equipment` → `edited_fields` `["description","equipment"]` and version +1. Re-sending an unchanged title doesn't add it. An unknown crew → 422 with `details[0].field == "crew_type"`. Duplicate equipment → 422. A stale version → 409 `VERSION_CONFLICT`, and the row is unchanged (edge 7). An approved order → 409 `WORK_ORDER_NOT_DRAFT` |
| 15 | `refresh` | `app/managers/work_order_manager.py`, `tests/test_work_order_manager_refresh.py` | After a real `SpatialMergeManager.place` adds a report (`tests/merge/helpers.place_report`), the read is `INCIDENT_CHANGED` (edge 3). A refresh then gives `is_stale: false`, a new `incident_report_count`, and `changes.updated` containing `title` and `priority` (where they changed). With `equipment` edited first, equipment is kept and listed in `changes.kept` (edge 13). An edited description → no model call. After a real `split` → the draft is rebuilt from the remaining reports, and the new incident has no order (edge 5). After the incident is absorbed (merged) → `INCIDENT_MERGED`, and refresh returns 409 `INCIDENT_NOT_OPEN` (edge 4). Wrong version → 409 |
| 16 | `approve` and `reject` | `app/managers/work_order_manager.py`, `tests/test_work_order_manager_decide.py` | Approving a fresh draft → `approved`, `decided_by` the display name, `decided_at` set, a `work_order_approved` event, the incident still open with an unchanged version (D4). Then update, refresh, approve and reject each → 409 `WORK_ORDER_NOT_DRAFT` (edge 9). A stale draft → 409 `WORK_ORDER_STALE` with `stale_reason` in details; refresh, then approve succeeds. A wrong version → 409 `VERSION_CONFLICT`. Reject with a reason → `rejected`, the event carries the reason, and a new draft can be created. A stale draft can be rejected |
| 17 | Concurrency (real threads, their own sessions, modelled on `tests/merge/test_merge_concurrency.py`) | `tests/test_work_order_concurrency.py` | **(a) Edge 8:** two threads draft the same incident after a `Barrier` in template mode → one row, `created` true once and false once, one `drafted` event; run 10 times. **(b) Edge 6, a deterministic lock proof:** a test session locks the incident `FOR UPDATE` and bumps its version (a merge in flight). An `approve` thread doesn't finish within 0.5 s. After the test session commits, the approve returns 409 `WORK_ORDER_STALE`. With the test session rolling back instead, approve succeeds. **(c) No deadlock:** `approve` and `place` (a join into the same incident) run 10 times with a 10 s join timeout; each run ends approved-then-stale-copy or 409, never approved at a version other than the one it checked. **(d)** An update and a reject racing on one order → exactly one wins, and the other gets `VERSION_CONFLICT` or `WORK_ORDER_NOT_DRAFT` |

### Phase 5: API and the incident payload

| # | Task | Files | Test |
|---|---|---|---|
| 18 | Schemas: requests with `extra="forbid"` and the limits; `WorkOrderResponse.from_view`, `DraftResponse`, `RefreshResponse` (the detail payload's `WorkOrderSummaryResponse` is Feature 7's); locations as `{lat, lon}`; timestamps in UTC with `Z` | `app/api/schemas/work_orders.py`, `tests/test_work_order_schemas.py` | An unknown field, a 121-character title, 21 items, a 121-character item, an empty reason and a 501-character reason each fail validation. `from_view` maps every field, and `merged_into_id` is set only for `INCIDENT_MERGED` |
| 19 | Wiring: `build_description_writer(settings)` (an `lru_cache`d `GeminiVisionModel` from `make_client(key, timeout_s=work_order_llm_timeout_s)`, or `model=None`), `get_work_order_manager`; `create_app` loads the work order rules into `app.state.work_order_rules` (a bad file stops the API, like the priority rules) | `app/api/deps.py`, `app/main.py`, `tests/test_work_order_startup.py` | `create_app` with a broken `WORK_ORDER_RULES_PATH` raises `WorkOrderRulesError` naming the field. With no key, or `WORK_ORDER_USE_LLM=false`, the writer has no model. No socket is opened at build time (`pytest-socket` would fail the test) |
| 20 | Router: six thin endpoints; `actor_name = session.display_name` | `app/api/routers/work_orders.py`, `app/main.py`, `tests/test_dispatcher_auth_guard.py` | The six routes are added to `KNOWN_GUARDED`, and the walk passes |
| 21 | API tests through `TestClient` with a signed-in client (the `tests/test_incidents_api.py` fixture pattern; the writer overridden with `model=None`, or a fake) | `tests/test_work_orders_api.py` | Each endpoint without a cookie → 401. Drafting a missing incident → 404 `INCIDENT_NOT_FOUND`. The response shapes match the spec's example keys plus the additions (a key-set assertion). An over-limit update → 422 `VALIDATION_ERROR` with `details`. Approve's `decided_by` is the login's display name. A stale approve → 409 `WORK_ORDER_STALE` with `details[0].message == "INCIDENT_CHANGED"`. The stream sees the work-order events: `IncidentEventFeed.after` returns them |
| 22 | `work_order` in Feature 7's detail payload: `RepositoryWorkOrderSummaryReader` (implements Feature 7's `WorkOrderSummaryReader`; uses `slot_for`, `staleness` and `can_draft`) and the one-line swap of `NoWorkOrders` in deps | `app/repositories/work_order_repository.py` (the reader), `app/api/deps.py`, `tests/test_incident_detail_work_order.py` | No order → `null`, and `can_draft` is true when open. A draft → `status: draft`, `description_source`, `drafted_at`. A stale draft → `is_stale: true`. Rejected → the reason, with `can_draft` true. Approved → `can_draft` false, and true after a reopen. The detail read's query count grows by at most 2 |
| 23 | Docs: `.env.example` (the five settings, with a comment that CI and evals set `WORK_ORDER_USE_LLM=false`); `CLAUDE.md` code layout line ("`app/work_orders/` is pure; work-order events never bump `incidents.version`; Gemini calls go through the shared budget and are counted in `work_order_llm_calls`") | `.env.example`, `CLAUDE.md` | `make lint` passes |

### Phase 6: frontend

Components use the civic-utility tokens, Lucide icons and CSS modules (R10). Reuse:
- **From Feature 7:** `components/ui/Dialog.tsx` (focus trap, Esc, return focus, full screen below `--bp-tablet`), `components/ui/Toast.tsx` (one polite live region), `components/dispatch/EmergencyNotice.tsx` (the dispatcher's 911 banner), `hooks/useSignOut.ts`, and `useIncidentStream({ onChange })`.
- **Already in the repo:** `components/ui/StatusLine.tsx` for the banners, `Button`, `ErrorSummary`, `Spinner`, `PriorityBadge`, `DamageTypeLabel` and `RequireSession`.
- **Copy into this page:** the skeletons and the not-found state, following `IncidentPage`'s page-local pattern. There's no shared `Skeleton`.

Every component test renders at 375 px and 1440 px where the layout differs (`test/matchMedia.ts`).

| # | Task | Files | Test |
|---|---|---|---|
| 24 | Types and the API client: `WorkOrder`, `WorkOrderView`, `IncidentNow`, `CrewOption`, the request types (the slot uses Feature 7's `WorkOrderSummary` in `types/incident.ts`); `draftWorkOrder`, `getWorkOrder`, `updateWorkOrder`, `refreshWorkOrder`, `approveWorkOrder`, `rejectWorkOrder` through `getJson`/`postJson` (which convert case and extract `error.message`) | `types/workOrder.ts`, `api/workOrder.ts`, `api/workOrder.test.ts` | The URLs and query string. snake_case on the wire, camelCase out. A 409 surfaces `code` and `details`. A missing `changes` defaults to empty lists |
| 25 | `lib/workOrderStale.ts`: `staleSummary(drafted, now)` builds the banner parts ("3 reports → 4 reports", "priority 82 → 90", "hazards now include Live wire", "location moved 40 m"), with the generic fallback; adds a haversine `distanceMetres` to `lib/geo.ts` | `lib/workOrderStale.ts`, `lib/geo.ts`, `lib/workOrderStale.test.ts` | Each fact alone and combined. Nothing nameable → "The incident changed since 14:12." Under 10 m of movement isn't mentioned. A location removed or added is described in words |
| 26 | `lib/workOrderForm.ts`: the form reducer (saved and current values, dirty fields, limits, the update payload of changed fields only, `keptToCheck` after a refresh, "Copy my changes" text) and `blockReasons` (the design's ordered approve-reason table, the save reason, the refresh reason) | `lib/workOrderForm.ts`, `lib/workOrderForm.test.ts` | Each row of the approve table wins over the ones below it. Save is disabled with no changes or over a limit. Refresh is disabled with unsaved changes. The payload omits unchanged fields. The copy text labels each changed field |
| 27 | `hooks/useWorkOrder.ts`: query `['workOrder', id]`; mutations put the response straight into that cache, and mark `['incident', incidentId]` and `incidentKeys.all` out of date with `refetchType: 'none'`; a 409 `VERSION_CONFLICT` sets `conflict` without touching the form; `WORK_ORDER_STALE` refetches; `WORK_ORDER_NOT_DRAFT` refetches and returns the decider for the toast | `hooks/useWorkOrder.ts`, `hooks/useWorkOrder.test.tsx` | Each mutation's cache write. No refetch of the incident queries. The conflict leaves the typed values in place. The not-draft path |
| 28 | Stream on the work order page: `hooks/useWorkOrderStream.ts` calls Feature 7's `useIncidentStream({ onChange })` and invalidates `['workOrder', id]` when the changed set contains the order's `incidentId` or is `'all'` (after a reconnect). It returns the stream state for the header. The stream is mounted per page, and there's no shared layout | `hooks/useWorkOrderStream.ts`, `hooks/useWorkOrderStream.test.tsx` | A change to the order's incident invalidates the query once. A change to another incident does nothing. `'all'` invalidates it |
| 29 | `ListEditor`: numbered items; ↑ ↓ Remove (44 px, named "Move 'Chipper' up", "Remove 'Chipper'"); Add with Enter; the empty, duplicate, 120-character and 20-item states; focus stays on a moved item and goes to the next after Remove | `components/workOrder/ListEditor.tsx`, `.module.css`, `ListEditor.test.tsx` | Keyboard-only add, move and remove. The disabled ↑ on the top item. Each state's copy. Focus after each action |
| 30 | `SourceBadge` (LLM, template, "· edited"; text plus icon) and the "Edited" chip | `components/workOrder/SourceBadge.tsx`, `.module.css`, `SourceBadge.test.tsx` | Both sources' text and icon. "· edited". No colour-only meaning (each state has distinct text) |
| 31 | `FactsPanel`: "From the incident · at 14:12", badge and type, hazards in words, reasons, location (4 decimals, source, `[Open in map]` → `/dispatch?incident=`), the live line with the changed part bold, "Description written by"; no location; a sticky, labelled scroll region at wide widths; the accordion at 375 px | `components/workOrder/FactsPanel.tsx`, `.module.css`, `FactsPanel.test.tsx` | Each state. The accordion summary carries the live count. `role="region"` and its label |
| 32 | `StaleBanner` (three kinds, with their actions: Refresh `aria-disabled` with a reason while unsaved; Go to merged incident; Go to incident) and `ConflictBanner` (Copy my changes, Reload) | `components/workOrder/StaleBanner.tsx`, `ConflictBanner.tsx` (both on `ui/StatusLine`), `WorkOrderBanners.test.tsx` | `role="status"`. Each kind's copy from task 25's summary. Merged and closed have no Refresh. Copy calls the clipboard and toasts "Copied" |
| 33 | `WorkOrderForm`: the labelled fields, counters (announced politely within 50 characters of a limit), inline errors with `aria-invalid`, "Not saved yet" rules, "Edited" chips with their description, "Kept your version — check it still matches" with `[It still matches]`, the crew `select` from `crewOptions` | `components/workOrder/WorkOrderForm.tsx`, `.module.css`, `WorkOrderForm.test.tsx` | Each field's limit message. The unsaved marker appears and clears on save. The kept line clears on "It still matches" |
| 34 | `DecisionBar`: Save · Approve (primary, `aria-disabled` with the reason linked by `aria-describedby`; activating it moves focus to the reason) · Reject… (ghost, danger); sticky; at 375 px fixed, with Reject on its own row, and static while an input has focus | `components/workOrder/DecisionBar.tsx`, `.module.css`, `DecisionBar.test.tsx` | Each reason from task 26 shows one at a time. Focus on activate. The button order in the DOM. The focus-within static class |
| 35 | `ApproveDialog` (summary, the "AI-drafted and you haven't edited it" line, the in-dialog stale line that `aria-disabled`s Approve and takes focus) and `RejectDialog` (a required reason, 500 characters, a GOV.UK error summary, the emergency-coloured confirm) on Feature 7's `ui/Dialog` | `components/workOrder/ApproveDialog.tsx`, `RejectDialog.tsx`, `WorkOrderDialogs.test.tsx` | The stale line appears when the prop flips while open. An empty reason shows the summary linked to the field. Focus returns to the opener |
| 36 | `DecidedSummary`: approved and rejected views as plain text and numbered lists, with no decision bar | `components/workOrder/DecidedSummary.tsx`, `.module.css`, `DecidedSummary.test.tsx` | Both views' copy, using the town time zone's clock time via `formatClockTime` |
| 37 | `WorkOrderPage` at `/dispatch/work-order?id=`. DOM order: banners (911, stale, conflict), title, facts, form, bar. States: loading skeleton (`aria-busy`), 404, error with Retry (edits kept), draft, decided. After a refresh: the toast, focus to `h1`. The leave dialog via react-router `useBlocker` (the app uses `createBrowserRouter`), plus `beforeunload` | `routes/dispatch/WorkOrderPage.tsx`, `.module.css`, `WorkOrderPage.test.tsx` | Every page state from the design table. Approve is disabled while stale or unsaved, with the reason. A 409 conflict shows the banner and keeps the input. A stale approve turns into the banner. Not-draft → the decided view with the toast "This order was already decided by Sam." Leaving with unsaved changes asks |
| 38 | Route `work-order` under `RequireSession` in `DispatchRoutes` | `routes/dispatch/DispatchRoutes.tsx`, `routes/dispatch/DispatchRoutes.test.tsx` | `/dispatch/work-order?id=…` renders the page when signed in, and redirects to login when not |
| 39 | `WorkOrderSlot` (design section 1: none yet, drafting, draft, stale, approved, rejected, closed or merged, draft failure with Try again). Draft → navigate to the page; the `primaryDemoted` prop (true while Feature 7's split toolbar shows) makes the button secondary | `components/workOrder/WorkOrderSlot.tsx`, `.module.css`, `WorkOrderSlot.test.tsx` | Each state's copy and button. "Drafting…" disables the button with `aria-live`. A 5xx shows the message and Try again. `canDraft: false` hides Draft |
| 40 | Replace Feature 7's empty `components/incident/WorkOrderSlotMount.tsx` with one that renders `<WorkOrderSlot incident={detail} primaryDemoted={…} />` | `components/incident/WorkOrderSlotMount.tsx`, its test | The slot renders with the detail's `workOrder`. With `primaryDemoted` true, the button is secondary, so the page still has exactly one primary |
| 41 | `npm run build`, `make lint` and a manual pass at 375, 768 and 1440 px with `prefers-reduced-motion` on; fix what it finds | (fixes only) | `make test` and `make lint` are green |

---

## Parallel or sequential

| Work | Can run in parallel with | Must wait for |
|---|---|---|
| 1 → 2 → 3 | 4–9 | Feature 7's migration 0008 on main (task 2 only) |
| 4 | 1–3, 5–9 | none |
| 5 → 6 | 7, 8, 9 | none |
| 7 | 5, 6, 8, 9 | 1 (enums) |
| 8 | 5–7, 9 | 7 (domain types) |
| 9 | 5–8 | 4, 7 |
| 10 | 11, 12 | 2, 3 |
| 11 → 12 | 10 | 3, 7 |
| 13 → 14 → 15 → 16 | sequential (same file) | 6, 8, 9, 10, 12 |
| 17 | 18–20 | 16 |
| 18 | 13–17 | 7 |
| 19 → 20 → 21 | sequential | 16, 18 |
| 22 | 23 | 16, and Feature 7's detail read on main |
| 23 | anything | 21 |
| 24 → 25, 26 | 25 and 26 in parallel; all can start once 18's shapes are fixed | 18 (or this plan's interface table) |
| 27, 28 | each other | 24; 28 also needs Feature 7's task 30 (`useIncidentStream`'s `onChange`) |
| 29–36 | each other | 24, 26; 32 also needs 25; 35 needs Feature 7's `Dialog` |
| 37 → 38 | sequential | 27, 29–36 |
| 39 → 40 | 29–37 | 24, 27, and Feature 7's incident page on main |
| 41 | none | everything |

Backend and frontend can run as two streams once task 18 is merged.

---

## Testing plan: spec edge cases → tests

| # | Edge case | Test |
|---|---|---|
| 1 | Daily limit used up, or a timeout | `tests/work_orders/test_description.py::test_rate_limited_and_timeout_use_template`; `tests/test_work_order_manager_draft.py::test_paused_for_daily_budget_uses_template_without_calling`, `::test_reserve_reached_uses_template`, `::test_model_error_uses_template_and_records_call` |
| 2 | Markdown, over 800 characters or empty | `tests/work_orders/test_description.py::test_invalid_output_falls_back[markdown-heading, bold, bullet, link, 801-chars, empty, two-paragraphs, bad-json]`, and the WARNING log names the prompt version (`caplog`) |
| 3 | The incident gains a report after drafting | `tests/test_work_order_manager_refresh.py::test_join_makes_draft_stale_then_refresh_clears_it`; `tests/test_work_order_manager_decide.py::test_stale_draft_cannot_be_approved` |
| 4 | The incident is merged into another | `tests/test_work_order_manager_refresh.py::test_absorbed_incident_is_merged_stale_and_refresh_409s` |
| 5 | The incident is split | `tests/test_work_order_manager_refresh.py::test_split_rebuilds_from_remaining_reports` |
| 6 | The incident changes between Approve and the commit | `tests/test_work_order_concurrency.py::test_approve_waits_for_incident_lock_then_sees_new_version`, `::test_approve_and_place_never_deadlock` |
| 7 | Two dispatchers edit one draft | `tests/test_work_order_manager_update.py::test_stale_version_is_conflict_and_changes_nothing`; `tests/test_work_order_concurrency.py::test_update_and_reject_race`; frontend `WorkOrderPage.test.tsx::conflict keeps typed text` |
| 8 | Two simultaneous drafts | `tests/test_work_order_concurrency.py::test_simultaneous_drafts_make_one_row[0..9]`; `tests/test_work_order_repository.py::test_second_insert_draft_returns_none` |
| 9 | Approving an approved order | `tests/test_work_order_manager_decide.py::test_decided_order_rejects_every_change`; `DecisionBar.test.tsx::approving shows spinner and blocks a second click` |
| 10 | No location | `tests/work_orders/test_crew_plan.py::test_no_location_adds_confirm_note`; `tests/test_work_order_manager_draft.py::test_unlocated_incident_drafts_with_null_location`; `FactsPanel.test.tsx::no location` |
| 11 | Downed line plus road blocked | `tests/work_orders/test_crew_plan.py::test_downed_line_with_road_blocked` |
| 12 | `people_in_danger` | `tests/test_work_order_manager_draft.py::test_people_in_danger_still_drafts`; `WorkOrderPage.test.tsx::shows the 911 notice` |
| 13 | Refresh after editing `equipment` | `tests/test_work_order_manager_refresh.py::test_edited_equipment_is_kept`; `tests/work_orders/test_stale.py::test_refresh_changes_lists_kept` |
| 14 | An invented fact in the LLM text | Not testable as a guarantee. `SourceBadge.test.tsx::llm badge says check before approving`; `ApproveDialog` shows "AI-drafted and you haven't edited it"; `test_description.py::test_request_contains_only_structured_fields_and_summaries`. Feature 9 may add a fact check later |

**Spec testing criteria:**
- **Happy path:** tasks 13, 14 and 16.
- **The LLM mocked to succeed or fail:** tasks 9 and 13.
- **`WORK_ORDER_USE_LLM=false`:** tasks 9 and 19.
- **The rule table:** task 6.
- **Frontend form, disabled reasons, 409 and the stale banner:** tasks 26, 32, 34 and 37.
- **Every endpoint returns 401:** tasks 20 and 21.
- **Concurrent drafting and approving:** task 17.

**Goal check:** the draft returns within the 5 s goal in template mode, and within the 8 s timeout plus about 200 ms with the model. `test_work_order_manager_draft.py::test_template_draft_is_fast` asserts under 500 ms. A slow fake (`time.sleep` past `WORK_ORDER_LLM_TIMEOUT_S`) is **not** used, because the real timeout lives in the HTTP client; `test_gemini_provider.py` already covers the mapping from timeout to `ModelUnavailable`.

---

## Cut or deferred

- The spec's nice-to-haves: the list endpoint and page, the print view, and the refresh-change highlighting beyond the toast's field list (week-4 order of cuts).
- The static map (design).
- A Feature 9 fact check on LLM text (edge 14).

---

## Gate 2 checklist

- [x] Every must-have requirement maps to tasks: 1 → 13, 20; 2 → 6, 7, 9, 13; 3 → 14; 4 → 8, 15; 5 → 15; 6 → 16, 17; 7 → 16; 8 → 13, 21; 9 → 14–17; 10 → 2, 17; 11 → 24–40
- [x] The design's eight spec and contract changes are in the plan: 1 (pause and Gemini only) → 9, 13; 2, 3, 4 → 34, 31; 5, 6, 8 → 2, 25; 7 → 22
- [x] Migration: no foreign keys, TEXT, `uuid_generate_v4()`, soft delete, partial indexes, reuses `update_updated_at()`, imports nothing from `app`; the ORM matches (`test_model_drift.py`)
- [x] R1: work-order actions take only row locks, always incident before order; a deterministic lock test and a deadlock test with real threads
- [x] Work-order events don't bump `incidents.version` (task 13 asserts it)
- [x] The Gemini budget is shared and counted; drafting never waits on the budget; tests never call Gemini (`FakeVisionModel`, `model=None`, `pytest-socket`)
- [x] Layering: pure `app/work_orders/` (enforced by `test_layer_imports.py`); SQL in the repository; transactions in the manager; thin router; the manager returns domain types and the router maps them
- [x] Tests first in every task; no task touches more than 3 files (task 7's fourth is a one-line list edit)
- [x] Every spec edge case has a named test
- [x] Frontend: every state in the design, 375/768/1440, `aria-disabled` with reasons, keyboard list editing, reduced motion

---

## Decisions made without asking

- **`work_order_llm_calls` table.** Without it, the budget guard can't see work-order calls. The alternative was a `gemini_calls` column on `work_orders`, but refreshes update the row in place, so its `created_at` can't place calls in time. The cheapest cut, if wanted: log only, and accept that the guard undercounts by a few calls a day.
- **`WORK_ORDER_LLM_RESERVE=20`** keeps the last 20 daily calls for reports (design change 1's intent: "never spends the last of the quota needed for reports").
- **Any extraction pause (rate limit too) means template**, not only `daily_budget`. A rate-limit pause means the worker is waiting on the same minute window.
- **No HTTP rate-limit bucket for drafting.** The budget guard's `GEMINI_RPM` already bounds model calls, the template is cheap, and the endpoints need a dispatcher session.
- **The Gemini call reuses `GeminiVisionModel`** with a `{description}` JSON schema, rather than a new text-only adapter. That reuses the error mapping and the SDK settings (retries off).
- **Fields kept after a refresh are tracked in the client only** (until saved or confirmed), as the design describes. A reload drops the "Kept your version" lines; the "Edited" chips remain, from the server.
- **`crew_options` in the read response** instead of a frontend copy of the crew labels, so the select and the server's validation share the rules file.
- **No event for update or refresh.** The spec defines only three kinds, and the contract flag covers only those.

## Risks

- **Feature 7 slips.** Tasks 22, 35 (its `Dialog`), 39 and 40 wait. The work order page itself (37, 38) only needs Feature 7's shared UI pieces; if those slip, task 35 builds a local dialog and Feature 7 adopts it.
- **The approve-versus-place deadlock test (17c) can be timing-sensitive.** It asserts only "no deadlock, and a consistent outcome", never which side wins.
- **`useBlocker` inside a lazily loaded descendant `<Routes>`.** It needs the data router, which `createBrowserRouter` provides at the root. If it misbehaves under the lazy route, fall back to intercepting the page's own links and `beforeunload`.
- **About 41 tasks (roughly 16–19 hours)** against a shared 15-hour week with Features 7 and 11. The week-4 plan's order of cuts applies: refresh highlighting is already cut; next would be the mobile-specific bar behaviour (task 34's focus-within rule) and the facts accordion (task 31), keeping the one-column layout.

## Questions settled by the lead (2026-12-24)

1. **Unclassified incidents can be drafted** with the generic `assessment_crew` and the safety note "Damage type not confirmed — assess before starting work." A dispatcher may want someone sent to look, and approval still needs a person. Task 6's `rules.yaml` uses this exact wording.
2. **The server enforces `WORK_ORDER_ALREADY_APPROVED`**, and `can_draft` drives the UI.
3. **`WORK_ORDER_LLM_RESERVE=20`** is fine.

The lead accepted departures 1–15 in the reconciliation note.

## What other week-4 plans must provide or agree with

- **`plan-incident` (Feature 7): agreed, and settled by the lead on 2026-12-24.**
  - **Migrations:** Feature 7 takes **0008** (the `closed_reason` CHECK that 0003 left out). Feature 8 takes **0009**, with `down_revision = "0008"`.
  - **Versions:**
    - Close and reopen bump `incidents.version`, with the row lock only.
    - Split bumps only the source, and a new incident starts at 1.
    - Undo bumps the source, and the absorbed incident if it's restored.
    - Work-order events never bump the version; task 13 tests that.
  - **The slot shape:** `id`, `status`, `is_stale`, `stale_reason`, `drafted_at`, `decided_by`, `decided_at`, `rejection_reason`, `description_source` (`llm|template`), `can_draft`. The newest non-deleted order is shown.
  - **Backend seam:** `WorkOrderSummary` is on `IncidentDetail` (`app/domain/incident_detail.py`). `WorkOrderSummaryReader` is in `app/managers/incident_detail_manager.py`. `WorkOrderSummaryResponse` is in `app/api/schemas/incident_detail.py`. `NoWorkOrders` is in `app/api/deps.py`, and task 22 replaces it.
  - **Frontend seam:**
    - `components/incident/WorkOrderSlotMount.tsx` takes the props `incident` and `primaryDemoted`, and task 40 fills it.
    - `ui/Dialog` and `ui/Toast`.
    - `dispatch/EmergencyNotice`.
    - `useIncidentStream({ onChange })` (Feature 7's task 30), mounted per page.
    - `useSignOut`.
    - The detail query key is `['incident', id]`.
  - **Photos** stream through `MediaStore.get`, and the public `/media` mount is removed. Work orders show no photos, so nothing here changes.
- **`plan-ship` (Feature 11):**
  - CI and the replay evals set `WORK_ORDER_USE_LLM=false` and no `GEMINI_API_KEY`.
  - The hosted demo can leave the LLM on with its own key; drafts then share the extraction budget through `work_order_llm_calls`.
  - `make reset` and the eval maintenance already truncate every public table, so the new tables need nothing extra.
