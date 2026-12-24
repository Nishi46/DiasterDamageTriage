# Plan: merge-engine

**Spec**: .planning/specs/merge-engine.md
**Epic**: disaster-damage-triage (Feature 5)
**Created**: 2026-12-23
**Status**: draft
**Mode**: backend only (Feature 7 adds the split and undo endpoints and buttons in week 3)

> **Reconciled by the lead (2026-12-23).** Where this note and the text below differ, this note wins (contracts R13):
> - **One confidence setting:** `EXTRACTION_MIN_CONFIDENCE` (D9, default 0.4). There is no `MERGE_MIN_CONFIDENCE`.
> - **Low-confidence placement:** week-2 task 1.3 passes the extraction ID to `place`, so the evidence says `low_confidence`. The report is placed as unclassified and is never a merge candidate by type.
> - **Low-confidence members in ranking:** they add the report count and `people_in_danger` (the 911 notice leans safe), but **no hazards and no severity**, because those come from the same doubtful run (the deer photo came back as `fallen_tree`).
> - **Who calls `recalculate`:** the merge manager calls it once per operation with every changed incident; `DefaultIncidentPipeline` no longer calls it.
> - **Build order:** week-2 phase 1, then Feature 5 (which lands `build_pipeline` with `NoopPriorityManager`), then Feature 6 (which swaps in `DefaultPriorityManager` in the same place). Feature 6 task 11 waits for Feature 5; if Feature 5 slips, task 11 moves to week 3 and edge cases 4–6 rely on the factory-based manager tests.
> - **Current extraction:** one rule everywhere, newest `created_at`, then `id` DESC (week-2 task 1.9 fixes `ExtractionRepository.current_for_report`).
> - **Undo with nothing left to move** fails with `NOTHING_TO_UNDO` and writes nothing (this spec wins over Feature 7's rule 9). A split that would empty an incident is `SPLIT_WOULD_EMPTY_INCIDENT`. Feature 7's spec adopts both names in week 3 and hides Undo when nothing is left.
> - **`incidents.version`** starts at 1, as in the model; only increments matter.
> - **Deferred as the plan says:** the Feature 7 endpoints and buttons, `explain`, `near_closed_incident_id`, edge case 12.

The spec and `_shared-contracts.md` are binding. Where they differ, these win: **R1** (type lock → incident rows `FOR UPDATE` in ascending ID order → `expected_version` → write and bump `version`), **R2** (blocks are never removed), **R3** (every time comparison and the oldest-first tie-break use `reports.received_at`), **R4** (locations only through `report_effective_locations`), **D9** (low-confidence extractions are placed as unclassified, `damage_type` NULL), and the spec's own *Reconciliation* (merge evidence carries `report_ids` and `absorbed_incident_id`; only `open` incidents are candidates).

This plan builds on the code after week-2 phase 1:
- **Q6** gives one importable `effective_locations` table object. This plan imports it and never defines another.
- **Q7** may move `Session` out of `app/domain/placement.py`. The plan names `MergeManager`, `PriorityManager`, `PlacementResult` and `IncidentPipeline` by name; their module may move.
- **1.3** adds `EXTRACTION_MIN_CONFIDENCE` (default 0.4). This plan reads that setting and adds no `MERGE_MIN_CONFIDENCE` (see Decisions).

---

## Interfaces other features depend on

### `MergeManager` (Feature 7 calls `split` and `undo`; the worker calls `place`)
```python
class MergeManager(Protocol):
    def place(self, session, report_id: UUID, extraction_id: UUID | None) -> PlacementResult: ...
    def split(self, session, *, incident_id: UUID, report_ids: Sequence[UUID],
              actor: Actor, actor_name: str | None = None,
              expected_version: int | None = None) -> SplitResult: ...
    def undo(self, session, *, incident_id: UUID, event_id: UUID,
             actor: Actor, actor_name: str | None = None,
             expected_version: int | None = None) -> UndoResult: ...
```
- All three run in the caller's transaction and never commit.
- `SplitResult(source_incident_id, created_incident_id, merge_blocks_created)`.
- `UndoResult(source_incident_id, target_incident_id, restored: bool, report_ids_moved, report_ids_skipped, merge_blocks_created)`.
- Feature 7 needs no business logic beyond reading these and mapping them to its response shapes (versions, counts and priority come from re-reading the incidents).

**Errors.** These are `ApiError`s, following the repo convention that managers raise them. The codes go in `app/domain/error_codes.py`, and the statuses come from Feature 7's API table:

| Code | Status | When |
|---|---|---|
| `INCIDENT_NOT_FOUND` | 404 | no incident with that ID (or it's soft-deleted) |
| `INCIDENT_CLOSED` | 409 | split or undo on a `closed` incident |
| `INCIDENT_NOT_OPEN` | 409 | split or undo on a `merged` incident |
| `VERSION_CONFLICT` | 409 | `expected_version` differs (details: `current is N`), or the incident's type changed while we waited for the lock |
| `REPORT_NOT_IN_INCIDENT` | 400 | a listed report isn't an active member |
| `SPLIT_WOULD_EMPTY_INCIDENT` | 400 | no member would stay behind (Feature 7 calls this `CANNOT_SPLIT_ALL`; see Questions) |
| `EVENT_NOT_FOUND` | 404 | no event with that ID |
| `EVENT_NOT_UNDOABLE` | 400 | not a `merge` event, an event on another incident, or the absorbed-side half of an incident merge |
| `ALREADY_UNDONE` | 409 | an event already has `reverses_event_id` equal to it |
| `NOTHING_TO_UNDO` | 409 | none of that merge's reports are still members (see Questions: Feature 7 says "mark undone") |

### Priority
- `SpatialMergeManager` calls `PriorityManager.recalculate(session, ids)` itself, once per operation, after the cached fields are recalculated.
- `ids` is every incident whose membership changed: the joined or new incident, the survivor, absorbed incidents, the source and target of a split or undo.
- Feature 6 skips the ones that aren't `open`.
- `DefaultIncidentPipeline` stops calling priority itself, so the call is never made twice.

### Evidence written (`incident_events.evidence`)
Every event includes `thresholds` (`max_distance_m`, `time_window_h`, `min_similarity`, `min_confidence`, `allow_incident_merge`). The keys are the union of what the merge spec and Feature 7 read:

| Event | Keys |
|---|---|
| `create` (placement) | `report_id`, `reason` (`no_candidate`, `no_location`, `low_confidence`, `unclassified`, `no_embedding`), `confidence` (for `low_confidence`), `nearest_rejected` (`incident_id`, `failed_check`, `distance_m`, `similarity`, `time_gap_s`) or null |
| `merge` (report joined) | `report_ids: [report]`, `report_id`, `absorbed_incident_id: null`, `matched_report_id`, `distance_m`, `similarity`, `time_gap_s`, `candidate_count`, `runner_up` or null |
| `merge` (absorbed; one on each side) | `report_ids` (the moved reports), `moved_report_ids`, `bridging_report_id`, `absorbed_incident_id`, `survivor_incident_id`, `paired_event_id` (the other side's event) |
| `create` (from split or undo) | `reason: split` or `undo`, `report_ids`, `source_incident_id` |
| `split` (source) | `report_ids`, `new_incident_id`, `blocks_written`, `actor_name` |
| `undo` (both sides, each with `reverses_event_id`) | `report_ids_moved`, `report_ids_skipped`, `target_incident_id`, `restored`, `blocks_written`, `actor_name` |

`failed_check` is the first check the nearest rejected member fails, in this fixed order: `damage_type`, `distance`, `time_window`, `embedding_model`, `similarity`, `blocked`.

---

## Architecture

| Component | Location | New or changed |
|---|---|---|
| Merge settings | `backend/app/config.py` | changed: `merge_max_distance_m=150`, `merge_time_window_h=12`, `merge_min_similarity=0.75` (0 < x ≤ 1), `merge_allow_incident_merge=True`, `merge_min_radius_m=10` |
| Domain types | `backend/app/domain/merge.py` | new: `MergeThresholds` (+ `from_settings`, `as_evidence`), `CreateReason`, `FailedCheck`, `MemberMatch`, `CandidateIncident`, `Decision`, `SplitResult`, `UndoResult` |
| Protocols | `backend/app/domain/placement.py` (or wherever Q7 moves them) | changed: `split` and `undo` added to `MergeManager` |
| Pure decision logic | `backend/app/merge/decide.py` | new: `decide(matches, incidents, blocked_incident_ids, cross_blocked, thresholds) -> Decision` |
| Pure cached-field rules | `backend/app/merge/cached.py` | new: `pick_damage_type(members, min_confidence)` |
| Candidate reads | `backend/app/repositories/merge_repository.py` | new: `placement_input`, `nearby_members`, `nearest_member`, `incidents_blocked_with`, `any_block_between`, `merge_event`, `is_undone` |
| Membership writes | `backend/app/repositories/incident_repository.py` | changed: `lock_type`, `lock_incidents`, `bump_versions`, `set_merged`, `reopen`, `soft_delete_links`, `insert_links`, `links_added_by`, `active_report_ids`, `insert_blocks`, `recalculate_cached` |
| Manager | `backend/app/managers/merge_manager.py` | new: `SpatialMergeManager(settings, priority)` |
| Pipeline | `backend/app/managers/incident_pipeline.py` | changed: `DefaultIncidentPipeline(merge)` only delegates; `StandaloneMergeManager` moves to `tests/extraction/fakes.py` as a test double |
| Wiring | `backend/app/worker/wiring.py` | changed: `build_pipeline(settings)` builds `SpatialMergeManager(settings, NoopPriorityManager())`. Feature 6 swaps the priority manager. |
| Error codes | `backend/app/domain/error_codes.py` | changed: the 10 codes above |
| Test helpers | `backend/tests/merge/helpers.py` | new: `vector_with_similarity`, `metres_east`, `place_report` (report + extraction + real `place`) |

No migrations. No new tables or columns.

---

## Algorithm notes (where this plan decides what the spec left open)

1. **`place` order.**
   - Already placed → `already_placed` (no lock, no writes).
   - Load the extraction:
     - `None` → `unclassified`;
     - `confidence < EXTRACTION_MIN_CONFIDENCE` → `low_confidence`, `damage_type` NULL (D9);
     - no embedding → `no_embedding`;
     - no effective location → `no_location`, with the type kept, since it's classified but can't merge.
   - None of these four take the lock.
   - Otherwise:
     - take the type lock;
     - run the candidate search;
     - lock every passing candidate row `FOR UPDATE ORDER BY id`;
     - drop any that are no longer `open` (a dispatcher closed one between the search and the row lock; close takes only row locks under R1);
     - run `decide` on what's left;
     - write;
     - recalculate;
     - call priority.
2. **Candidate search is one set-based query** (`nearby_members`). It returns every active member of any open incident within `MERGE_MAX_DISTANCE_M` of the report (`ST_DWithin` on geography through the view), whatever its type. Each row carries:
   - the distance;
   - `time_gap_s` (from `received_at`);
   - `same_type`;
   - `same_model`;
   - `similarity = 1 - (embedding <=> :e)`, only when `embedding_model` matches, else NULL;
   - `pair_blocked`.

   The member's embedding is its **current** extraction: a `LATERAL` newest-succeeded subquery. Python applies the checks, so it can name the failed check of the nearest rejected member. When nothing is within the distance, `nearest_member` does one KNN lookup (`ORDER BY location <-> :p LIMIT 1`) over open incidents' members, giving `failed_check = distance`.
3. **Whole-incident block.** `incidents_blocked_with(report_id, incident_ids)` excludes any candidate where the report is blocked with **any** active member, not only the nearby ones.
4. **Several candidates.**
   - Rank them by similarity (highest first), then distance (shortest), then incident age (oldest). Age is the earliest `received_at` among active members (R3).
   - With incident merging on, consider the rest in rank order. Absorb each unless `any_block_between(its members, the merged set so far + the new report)`. The set grows as incidents are absorbed, so two absorbed incidents that are blocked from each other can't both come in.
   - The survivor is the most active reports, then oldest, among the winner and the absorbable ones.
5. **Events on the survivor:** one report-joined `merge` event, plus one absorbed `merge` per absorbed incident (and its pair on the absorbed side). Each can be undone separately. Undoing the join never moves absorbed reports, and the other way round.
6. **Undo of an absorbed merge** targets the survivor-side event:
   - It reopens the absorbed incident and moves the still-present reports back.
   - Their new links get `added_by_event_id` = the restored side's `undo` event.
   - Each side's `undo` event has `reverses_event_id` pointing at its own half of the pair, so neither half shows as undoable again.
   - Undo of a join creates a new incident: a `create` event with reason `undo`, plus an `undo` event on the source.
7. **Split and undo locking.**
   - Read the incident's `damage_type` without a lock, then take the type lock (`'merge:unclassified'` when it's NULL).
   - Then lock the source, and the restored incident for an absorbed undo, `FOR UPDATE` in ascending ID order.
   - Re-read: if the type changed, raise `VERSION_CONFLICT`. Advisory xact locks can't be swapped mid-transaction, and taking a second type lock out of order could deadlock.
   - Then check status, then `expected_version`.
8. **Versions.** Every incident that gets an event in the operation is bumped by 1. A new incident starts at the column default.
9. **Cached fields** (`recalculate_cached`) are computed for `open` incidents only; merged ones keep their last values for history.
   - One SQL statement per incident computes `centroid`, `radius_m` (`max(min_radius, max(ST_Distance(centroid, m) + coalesce(accuracy_m, 0)))`) and `report_count`.
   - `damage_type` comes from `pick_damage_type` over the members' current extractions. It ignores low-confidence and failed ones; the most common type wins; a tie goes to the most recent `received_at`; it's NULL when there are none.
10. **`merge_blocks`** are written as sorted pairs with `INSERT … ON CONFLICT (report_a_id, report_b_id) WHERE deleted_at IS NULL DO NOTHING`, which matches the partial unique index. `blocks_written` counts the new rows only.

---

## Tasks

Write the test first in every task. Paths are relative to `backend/`.

### Phase 1: settings, types and pure logic (no database)

| # | Task | Files | Test |
|---|---|---|---|
| 1 | Merge settings with defaults and validation | `app/config.py`, `tests/test_config_merge.py` | The defaults match the spec; `MERGE_MIN_SIMILARITY=0` and `1.5` are rejected; distance, window and radius must be positive; the env vars override |
| 2 | Domain types and protocol additions: `MergeThresholds.from_settings(settings)` (reads `extraction_min_confidence` from task 1.3) and `as_evidence()`; `CreateReason`, `FailedCheck`; `MemberMatch`, `CandidateIncident`, `Decision`, `SplitResult`, `UndoResult`; `split` and `undo` on `MergeManager` | `app/domain/merge.py`, `app/domain/placement.py`, `tests/test_merge_domain.py` | `as_evidence()` has exactly the five threshold keys with plain JSON values; the `FailedCheck` order is the documented one; mypy strict passes with the extended protocol |
| 3 | `decide()`: checks per member, the matched member per incident (highest similarity), the whole-incident block exclusion, ranking, the absorption loop with the growing set, the survivor rule, runner-up, nearest rejected and its first failed check | `app/merge/__init__.py`, `app/merge/decide.py`, `tests/merge/test_decide.py` | Table-driven with hand-built `MemberMatch` lists: one passing → join; none → `no_candidate` with the nearest rejected and the right `failed_check` for each of the six checks; similarity ties broken by distance, then age; the survivor is the bigger incident even when it isn't the winner; a cross-block keeps that candidate out of the absorb list; A–B allowed, A–C allowed, B–C blocked → only the first by rank is absorbed; `allow_incident_merge=False` → join only the winner; a member with `similarity=None` (other model) never passes |
| 4 | `pick_damage_type` | `app/merge/cached.py`, `tests/merge/test_cached.py` | Majority wins; a tie goes to the most recent `received_at`; low-confidence and missing extractions are ignored; all ignored → None |

### Phase 2: repositories (real Postgres)

| # | Task | Files | Test |
|---|---|---|---|
| 5 | Test helpers: `vector_with_similarity(s, seed)` returns a pair of unit 768-vectors with cosine `s`; `metres_east(point, m)`; `place_report(session, manager, *, at, received_at, similarity_to, damage_type, confidence, embedding_model)` | `tests/merge/__init__.py`, `tests/merge/helpers.py`, `tests/merge/test_helpers.py` | pgvector's `1 - (a <=> b)` for the pair equals `s` within 1e-6 for 0.5, 0.75 and 0.9; `ST_Distance` of `metres_east(p, 40)` is 40 ± 0.5 m |
| 6 | `MergeRepository` reads: `placement_input`, `nearby_members`, `nearest_member`, `incidents_blocked_with`, `any_block_between` | `app/repositories/merge_repository.py`, `tests/test_merge_repository.py` | The location comes from the view (a soft-deleted report has none); soft-deleted links and `merged`, `closed` or soft-deleted incidents are excluded; a member's **current** extraction is the newest succeeded one (an older or failed row is ignored); another `embedding_model` → `similarity` None; `time_gap_s` uses `received_at`, not `created_at`; a block is found whichever way round the pair is stored; `nearest_member` returns the closest member beyond the radius |
| 7 | `IncidentRepository` locks and status: `lock_type(type or None)`, `lock_incidents(ids) -> rows (id, status, damage_type, version)` in ascending ID order, `bump_versions`, `set_merged(absorbed, survivor)`, `reopen` | `app/repositories/incident_repository.py`, `tests/test_incident_repository_locks.py` | `lock_type` shows one advisory lock in `pg_locks` for this backend, gone after commit; `lock_incidents` returns rows sorted by ID whatever the input order, and skips soft-deleted ones; `set_merged` satisfies `ck_incidents_merged_into`; `reopen` clears `merged_into_id`; versions go up by 1 |
| 8 | `IncidentRepository` membership: `soft_delete_links(incident_id, report_ids, removed_by_event_id) -> moved ids`, `insert_links`, `links_added_by(event_id, incident_id)` (active only), `active_report_ids`, `insert_blocks(pairs, event_id) -> int` | `app/repositories/incident_repository.py`, `tests/test_incident_repository_membership.py` | A soft delete sets both `deleted_at` and `removed_by_event_id` (the CHECK holds) and never edits a row any other way; re-adding a report after its link is soft-deleted works (partial unique index); a second active link raises `IntegrityError`; blocks are stored sorted, a duplicate returns 0 new rows, and nothing removes blocks |
| 9 | `recalculate_cached(ids, *, min_radius_m, min_confidence)` | `app/repositories/incident_repository.py`, `tests/test_incident_recalculate.py` | Two members 40 m apart → the centroid is 20 ± 1 m from each; the radius covers each member's distance plus its accuracy; a single exact point gives `min_radius`; no located members → NULL centroid and radius; the type is the majority and ignores a low-confidence member; `report_count` counts active links only; merged incidents are left alone |

### Phase 3: the manager

| # | Task | Files | Test |
|---|---|---|---|
| 10 | `SpatialMergeManager.place`, the paths that never merge | `app/managers/merge_manager.py`, `tests/merge/test_place_standalone.py` | Already placed → `already_placed`, no new rows; `None` → `unclassified`; confidence 0.1 → `low_confidence`, `damage_type` NULL, evidence has the confidence; 0.4 → merge path; no location → `no_location` with the type kept; for all four, no advisory lock in `pg_locks` before commit; the incident starts at version 1 and priority is called with `[incident_id]` (spy) |
| 11 | `place` join and no-candidate paths, with R1 row locks and the closed-after-search re-check | `app/managers/merge_manager.py`, `tests/merge/test_place_join.py` | 40 m, 10 min, 0.9 → one incident, 2 links, a `merge` event whose `distance_m`, `similarity`, `time_gap_s`, `matched_report_id` and `thresholds` match, and the version bumped. Each of these → two incidents with `nearest_rejected.failed_check` set: 400 m (`distance`), a different type (`damage_type`), 20 h by `received_at` (`time_window`), similarity 0.5 (`similarity`), another embedding model (`embedding_model`), a blocked pair (`blocked`). A closed incident → not a candidate. A candidate closed between search and lock (a repository double that closes it after `nearby_members`) → `no_candidate`. An identical resubmission (same hash, same vector, same spot) → merges |
| 12 | `place` with several candidates and absorption | `app/managers/merge_manager.py`, `tests/merge/test_place_absorb.py` | A (2 reports) and B (1), with the new report passing both → B `merged` with `merged_into_id = A`; a join event and absorbed events on both sides, linked by `paired_event_id`; B's links soft-deleted with B's event and re-inserted on A with A's event; A's cached fields recalculated; priority called with {A, B}. The winner is B but the survivor is A. A cross-block between A and B → no absorption, and the report joins the winner only. `MERGE_ALLOW_INCIDENT_MERGE=false` → no absorption. A member blocked with the new report → its whole incident is excluded even when another member passes |
| 13 | `split`, with the error codes | `app/managers/merge_manager.py`, `app/domain/error_codes.py`, `tests/merge/test_split.py` | 1 of 3 moved → a new incident with a `create` event (reason `split`), a `split` event on the source, 2 block pairs, both recalculated, both versions bumped, priority called with both; then a report near both joins one but doesn't merge them back (edge 2). Errors: unknown incident, a report not in it, all reports listed, closed, merged, stale `expected_version` (`current is N` in details). Every error writes nothing (row counts compared before and after) |
| 14 | `undo` | `app/managers/merge_manager.py`, `tests/merge/test_undo.py` | Undoing a join → those reports go to a new incident and blocks are written. Undoing an absorb → B is reopened with its original reports, the bridging report stays in A, and both undo events reverse their own halves. An old merge undone after later merges → only its own reports move (edge 9). All already split off → `NOTHING_TO_UNDO`, no rows written (edge 10). Undoing twice → `ALREADY_UNDONE`. A `create` event, another incident's event, or the absorbed-side half → `EVENT_NOT_UNDOABLE`. An unknown event → `EVENT_NOT_FOUND`. A closed incident → `INCIDENT_CLOSED`. After either undo, the next nearby report doesn't re-merge the separated reports |
| 15 | Concurrency tests (real threads, each with its own session, modelled on `test_extraction_idempotency.py`) | `tests/merge/test_merge_concurrency.py` | (a) Two threads place two reports of the same spot after a `Barrier` inside a wrapping pipeline, just before `place`. Exactly one incident with 2 links, and no errors. Parametrized 20 times. (b) A deterministic proof of the lock: thread A pauses after `lock_type` (a hook event); thread B of the same type doesn't finish within 0.5 s, and B of another type does. (c) `split` and `place` on the same incident at once → no deadlock (a 10 s join timeout), and the end state is consistent: active links equal `report_count`, and the blocks are honoured. (d) A test thread holds the incident row `FOR UPDATE` and closes it while `place` waits on the row lock → `place` creates a new incident instead of joining the closed one |
| 16 | Performance: seed 500 placed reports spread over the town (task 5 helpers, plain inserts), then time 10 `place` calls | `tests/merge/test_merge_performance.py` | The median wall time of `place` is under 100 ms. `EXPLAIN` of `nearby_members` uses `idx_reports_location` (asserts the plan text contains the index name) |

### Phase 4: wiring

| # | Task | Files | Test |
|---|---|---|---|
| 17 | Swap in the real manager: `DefaultIncidentPipeline(merge)` only delegates; `build_pipeline(settings)` builds `SpatialMergeManager(settings, NoopPriorityManager())`; delete `StandaloneMergeManager` from `app/` | `app/managers/incident_pipeline.py`, `app/worker/wiring.py`, `tests/test_worker_wiring.py` | `build_pipeline` returns a pipeline whose merge manager is a `SpatialMergeManager` with the configured thresholds; the pipeline calls `place` once and never calls priority itself |
| 18 | Keep Feature 3's tests about extraction, not merging: move `StandaloneMergeManager` into `tests/extraction/fakes.py` as the harness default; rewrite `test_incident_pipeline.py` against `SpatialMergeManager` (classified, unclassified, already placed) | `tests/extraction/harness.py`, `tests/extraction/fakes.py`, `tests/test_incident_pipeline.py` | The full `uv run pytest` is green; the tests that expect N incidents for N same-text reports (`test_extraction_manager.py` same-hash, `test_worker_e2e.py` 100-report replay) still pass with the harness default |
| 19 | End-to-end through `build_worker` (the real wiring): fix the 100-report replay test to assert links and jobs, not incidents, and add the week-2 checkpoint as a test | `tests/test_worker_e2e.py`, `tests/test_merge_e2e.py` | Two reports 8 m and 4 min apart with the same fake output → one incident, `report_count = 2`, a `merge` event; a third with confidence 0.1 → its own incident with `damage_type` NULL; the replay test's 100 reports all get exactly one active link |
| 20 | Docs and env: the merge settings in `.env.example`; a `CLAUDE.md` *Code layout* line ("`app/merge/` is pure decision logic; `SpatialMergeManager` owns the R1 locks and calls priority") | `.env.example`, `CLAUDE.md` | `make lint` passes |

---

## Parallel or sequential

| Work | Can run in parallel with | Must wait for |
|---|---|---|
| 1, 4 | each other, and phase 1 of week 2 | none |
| 2 | 4 | 1, and week-2 task 1.3 (`extraction_min_confidence`) and 1.2 (Q7 protocol move) |
| 3 | 4, 5 | 2 |
| 5 | 3, 4 | 2 |
| 6 | 7, 8 | 5, and week-2 task 1.1 (Q6 shared view object) |
| 7, 8 | 6, and each other (same file: one builder, or merge carefully) | 5 |
| 9 | 6 | 4, 8 |
| 10 → 11 → 12 | sequential (same file) | 3, 6–9 |
| 13 → 14 | sequential (same file); can start after 11 | 11 |
| 15, 16 | each other | 12, 14 |
| 17 → 18 → 19 | sequential | 12 (place complete); 19 also after 15 |
| 20 | anything | 17 |
| Feature 6 (phase 3) | phases 1–2 here | 17 (it swaps `NoopPriorityManager` in the same `build_pipeline`) |

---

## Testing plan: spec edge cases → tests

| # | Edge case | Test |
|---|---|---|
| 1 | Two reports of the same tree at once | `test_merge_concurrency.py::test_simultaneous_same_spot_makes_one_incident[0..19]`, `::test_same_type_waits_for_the_lock`, `::test_other_type_does_not_wait` |
| 2 | Near two incidents that were split apart | `test_split.py::test_next_report_does_not_rejoin_split_incidents`; `test_place_absorb.py::test_cross_block_prevents_absorption` |
| 3 | A long flooded street | `test_decide.py::test_distance_is_to_nearest_member_not_centroid`; `test_place_join.py::test_chain_along_street_joins_by_nearest_member` (three reports 120 m apart in a line → one incident) |
| 4 | No location | `test_place_standalone.py::test_no_location_is_standalone_and_takes_no_lock` |
| 5 | Low confidence | `test_place_standalone.py::test_low_confidence_is_unclassified_standalone`, `::test_confidence_at_threshold_can_merge`; `test_merge_e2e.py::test_low_confidence_report_stays_unclassified` |
| 6 | Different embedding models | `test_merge_repository.py::test_other_embedding_model_has_no_similarity`; `test_place_join.py::test_mismatched_embedding_model_does_not_merge` |
| 7 | Identical resubmission | `test_place_join.py::test_identical_resubmission_merges` |
| 8 | Lands where an incident was closed | `test_place_join.py::test_closed_incident_is_not_a_candidate`; `test_merge_concurrency.py::test_closed_while_waiting_for_row_lock` |
| 9 | Undo an old merge after later merges | `test_undo.py::test_undo_old_merge_moves_only_its_reports` |
| 10 | Undo a merge whose reports were all split off | `test_undo.py::test_nothing_to_undo_changes_nothing` |
| 11 | Split would empty the source | `test_split.py::test_split_all_is_rejected` |
| 12 | Absorbed incident has a work order | **Deferred** to Feature 8 (week 3): there's no `work_orders` table yet. `test_undo.py::test_undo_absorb_restores_original_incident_id` covers the ID stability it relies on |
| 13 | Clock differences | `test_merge_repository.py::test_time_gap_uses_received_at`; `test_place_join.py::test_twenty_hours_apart_by_received_at_does_not_merge` (the same `created_at`, `received_at` 20 h apart) |

**Spec testing criteria:**
- **Happy path:** tasks 11 (join, the four rejections), 12 (absorption) and 9 (cached fields).
- **Split and undo:** tasks 13 and 14.
- **Twenty concurrent repeats:** task 15a.
- **Standalone paths without the lock:** task 10.
- **Model mismatch:** task 11.
- **Block cases:** tasks 11 and 12.
- **Double placement:** task 10.

**Goal checks:** the <100 ms target is task 16. "Never re-merged after split or undo" is tested in tasks 13 and 14. Precision and recall are Feature 9's measurement and are never claimed here.

---

## Deferred from the spec (week 2)

- **Feature 7, week 3:** the `POST /incident/split` and `/incident/undo-merge` endpoints, the buttons, and the mapping of the result types to Feature 7's response shapes. The manager methods, error codes and evidence are complete now.
- **Nice to have, not built:** `python -m app.merge.explain` and the `near_closed_incident_id` hint. Both can be added later without changing the schema: `decide()` already returns every member's checks, and the explain command only prints them.
- **Edge 12:** work orders on absorbed incidents (Feature 8).

---

## Gate 2 checklist

- [x] Every must-have requirement (1–9) maps to a task: 1 → 10–12, 17; 2 → 3, 6, 11; 3 → 12; 4 → 13, 14; 5 → 8, 11–14; 6 → 9, 12–14; 7 → 7, 15; 8 → 2, 10–14; 9 → 1
- [x] The R1 locking order is implemented in one place (the manager) and tested with real threads, including a deterministic lock proof
- [x] R3 (`received_at`), R4 (the view only) and D9 (low confidence is unclassified) each have a test that would fail if they were ignored
- [x] No migration; the ORM models are unchanged, so `test_model_drift.py` is unaffected
- [x] Layering: pure logic in `app/merge/`, SQL in repositories, the transaction and locks in the manager; nothing commits
- [x] Links are soft-deleted with an event reference; incidents and blocks are never hard-deleted; `reports` and `report_extractions` are read only (tasks 6 and 8 assert it)
- [x] Tests first in every task; no task touches more than 3 files
- [x] Deferred items are named
- [x] The worker swap is planned, and Feature 3's tests keep their meaning

---

## Decisions made without asking

- **One confidence setting.** The spec's `MERGE_MIN_CONFIDENCE` is dropped in favour of D9's `EXTRACTION_MIN_CONFIDENCE`, because two thresholds for one meaning would drift. `place()` checks the confidence itself, whatever task 1.3 does upstream.
- **The merge manager calls priority**, not the pipeline. Split and undo don't go through the pipeline, and an absorb changes more than one incident.
- **`StandaloneMergeManager` becomes a test double** in `tests/extraction/fakes.py`, so Feature 3's tests keep testing extraction. Same-text test reports would otherwise all merge.
- **Separate events for the join and each absorption**, linked by `paired_event_id`, so each can be undone on its own.
- **Candidate checks run in Python over one set-based query**, so the evidence can name the failed check. At this scale the radius returns tens of rows.
- **`no_embedding` create reason** for a succeeded extraction without an embedding. Feature 3 never writes one, but the column allows NULL.
- **Incident age = the earliest active member `received_at`** (R3), not `incidents.created_at`.
- **A type change while waiting for the type lock** raises `VERSION_CONFLICT` instead of taking a second type lock.
- **`ApiError` from the manager**, with Feature 7's statuses, following the repo convention that managers raise `ApiError`.
- **Evidence keys are the union** of the merge spec's and Feature 7's names, so neither spec's reader breaks.
- **`split` and `undo` take keyword-only `incident_id`, `actor_name` and `expected_version`.** The spec's `undo(event_id, actor)` doesn't have them; Feature 7's API needs them.
- **Absorption checks blocks against the growing merged set**, not only pairwise with the survivor.

## Risks

- **Existing tests assume one incident per report.** Task 18 contains this. If more tests break than the two named, it eats time.
- **The <100 ms test can be flaky** on a loaded CI runner. If it flakes, it gets a generous limit in CI and the real figure is measured locally, never claimed.
- **Feature 13 replaces the view** with a geocode `COALESCE`, which can stop `idx_reports_location` being used. Task 16's `EXPLAIN` assertion will catch it then.
- **Phase 1 dependencies.** Q6, Q7 and 1.3 must land first; if they slip, tasks 2 and 6 wait.
- **Concurrency tests and test-database truncation.** Threads must commit and close their sessions before teardown truncates. The existing idempotency test shows the pattern.

## Questions for the lead

1. **`NOTHING_TO_UNDO`.** The merge spec (edge 10) says fail and change nothing. Feature 7 (rule 9) says "the event is marked undone and nothing moves". The plan follows the merge spec. The Feature 7 version stops the history showing an undo button that always fails. Which wins?
2. **`SPLIT_WOULD_EMPTY_INCIDENT` (merge spec) vs `CANNOT_SPLIT_ALL` (Feature 7 API).** The plan uses the merge spec's code; Feature 7 maps it. Should one spec change instead?
3. **Week-2 task 1.3:** does it pass the extraction ID through with the low confidence (so evidence says `low_confidence` with the value), or pass `None` (evidence says `unclassified`)? The plan prefers the first, and handles either.
4. **Feature 6** reads `MERGE_MIN_CONFIDENCE` for its `LOW_CONFIDENCE` reason. With the single-setting decision, it should read `EXTRACTION_MIN_CONFIDENCE`. Can you pass that to `plan-priority`?
5. **`incidents.version` default:** Feature 7 says 0, and the model has 1. The plan only relies on increments. Is anything expecting a new incident to be 0?
