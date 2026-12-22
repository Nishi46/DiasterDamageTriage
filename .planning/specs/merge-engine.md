# Spec: merge-engine

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 5)

---

## Problem

After a storm, the same fallen tree gets reported five times from five slightly different spots, with different wording. If each report becomes its own pin, the dispatcher's list fills with duplicates and the worst damage is buried. Reports about the same damage have to combine into one incident automatically. Every combination must be explainable, and reversible when it's wrong.

## Goal

- On the Feature 9 eval set: merge precision ≥ 90% and merge recall ≥ 80%, measured over pairs of reports.
- Every automatic merge stores the evidence that justified it.
- After a dispatcher's undo or split, the separated reports are never automatically combined again.
- Placing a report takes under 100 ms of database time at 500 reports. Two reports arriving at once for the same spot never produce two incidents where one was intended.

## User Stories

- As the **dispatcher**, when three residents report the same tree, I see one incident with three reports, not three pins.
- As the **dispatcher**, I can see *why* reports were merged ("34 m apart, 0.91 similar, 7 min apart").
- As the **dispatcher**, when I split two incidents apart, the next nearby report doesn't merge them back together.
- As the **developer**, I can tune the distance, time and similarity thresholds against the eval set, because every decision recorded the values it used.

## Requirements

### Must have
1. **`SpatialMergeManager`** implements `MergeManager.place(session, report_id, extraction_id | None) -> PlacementResult`, the interface defined in the Feature 3 spec, and replaces `StandaloneMergeManager` there through dependency injection.
2. **Finding candidates and choosing one,** as described in *Algorithm*.
3. **Merging incidents** when a new report connects two or more existing incidents, subject to the block rules.
4. **Undo and split as manager methods:** `split(session, incident_id, report_ids, actor)` and `undo(session, event_id, actor)`. Feature 7 makes these available through the API and UI. The logic lives here so automatic and manual changes share one locking and event model.
5. **Writing `merge_blocks`** on every split and undo, and checking them during every automatic decision.
6. **Recalculating the cached fields** (centroid, radius, damage type, report count) for every incident affected, followed by `PriorityManager.recalculate`, inside the same transaction.
7. **Locking** so that placements, splits and undos for the same damage type run one at a time (see *Concurrency*).
8. **Evidence and the thresholds used** are written on every `create`, `merge`, `split` and `undo` event.
9. **Settings:**

   | Setting | Default |
   |---|---|
   | `MERGE_MAX_DISTANCE_M` | 150 |
   | `MERGE_TIME_WINDOW_H` | 12 |
   | `MERGE_MIN_SIMILARITY` | 0.75 |
   | `MERGE_MIN_CONFIDENCE` | 0.4 |
   | `MERGE_ALLOW_INCIDENT_MERGE` | true |
   | `MERGE_MIN_RADIUS_M` | 10 |

### Nice to have
- A command, `python -m app.merge.explain --report-id ...`, that prints every candidate considered and the reason each one passed or failed.
- A `near_closed_incident_id` hint in a `create` event's evidence when a new report lands on a closed incident's spot.

### Out of scope
- Background re-clustering of existing incidents. Merging is only ever triggered by placing a new report.
- Merging across damage types (a tree that caused flooding stays two incidents).
- Learning thresholds automatically. Feature 9 tunes them by hand.
- Working out locations from landmarks (Feature 13). Reports without a location are handled below.
- The API endpoints and UI for split and undo (Feature 7).

---

## Data Model

No new tables or columns. This feature follows the design decided in CLAUDE.md, using the Feature 1 tables exactly:
- `reports` and `report_extractions` are read only.
- An `incidents` row's cached fields are updated. A merged incident gets `status = merged` and `merged_into_id`.
- `incident_events` rows are only ever appended.
- `incident_reports` links are soft-deleted with `removed_by_event_id`, and new links carry `added_by_event_id`. A link is never edited in place.
- `merge_blocks` pairs are inserted in the stored order (`report_a_id < report_b_id`). Pairs that already exist are ignored, and pairs are never removed.

**Evidence shapes** (`incident_events.evidence`):
```json
// merge (report joined an incident)
{ "report_id": "...", "distance_m": 34.2, "similarity": 0.91, "time_gap_s": 420,
  "matched_report_id": "...", "candidate_count": 2,
  "runner_up": { "incident_id": "...", "similarity": 0.80, "distance_m": 120.5 },
  "thresholds": { "max_distance_m": 150, "time_window_h": 12, "min_similarity": 0.75 } }

// merge (incident absorbed) — written on BOTH survivor and absorbed incident
{ "bridging_report_id": "...", "absorbed_incident_id": "...", "survivor_incident_id": "...",
  "moved_report_ids": ["..."], "thresholds": { ... } }

// create
{ "report_id": "...", "reason": "no_candidate" | "no_location" | "low_confidence" | "unclassified",
  "nearest_rejected": { "incident_id": "...", "failed_check": "similarity", "similarity": 0.61, "distance_m": 40.0 },
  "thresholds": { ... } }

// split / undo
{ "moved_report_ids": ["..."], "to_incident_id": "...", "blocks_written": 6, "reversed_event_id": "..." }
```

---

## Algorithm

**`place(report, extraction)`** runs inside the caller's transaction:

1. **Already placed?** If the report has an active `incident_reports` link, return `already_placed=True`.
2. **Can it be merged at all?** If there's no extraction (unclassified), no `location`, or the extraction's `confidence` is below `MERGE_MIN_CONFIDENCE`, create a standalone incident with the matching `create` reason and stop.
3. **Lock** on the damage type (see *Concurrency*).
4. **Find candidates.** These are open, non-deleted incidents of the same `damage_type` that have at least one active member report `m` meeting all of these:
   - **Distance:** `ST_DWithin(m.location, report.location, MERGE_MAX_DISTANCE_M)` (geography, metres). Distance is measured to the nearest member report, not to the centroid, so long incidents like a flooded street still match.
   - **Time:** `abs(report.created_at - m.created_at) <= MERGE_TIME_WINDOW_H`.
   - **Similarity:** the cosine similarity between the report's embedding and `m`'s current extraction embedding is at least `MERGE_MIN_SIMILARITY`. Only extractions with the **same `embedding_model`** are compared; a member with a different model can't satisfy this check.
   - **Not blocked:** the pair (report, `m`) is not in `merge_blocks`. Also, if the report is blocked with **any** active member of the incident, that whole incident is excluded.

   For each candidate, the passing member with the highest similarity is recorded as the `matched_report_id`.
5. **No candidates:** create a new incident with reason `no_candidate`, recording the closest rejected candidate and which check it failed, to help with recall tuning.
6. **One candidate:** add the report to it with a `merge` event.
7. **Several candidates:**
   1. Sort by similarity (highest first), then distance (shortest first), then incident `created_at` (oldest first). The first is the *winner*.
   2. If `MERGE_ALLOW_INCIDENT_MERGE` is on, every other candidate that **also passed every check** is absorbed into the survivor, unless any pair of reports across the two incidents is in `merge_blocks`. Those incidents stay separate.
   3. The *survivor* is the incident with the most active reports (ties go to the oldest). It isn't always the winner, so the longest-lived incident keeps its ID, and any work order linked to it.
   4. The report joins the survivor.
8. **Absorbing an incident:**
   1. Write one `merge` event on the survivor and one on the absorbed incident.
   2. Soft-delete the absorbed incident's active links (`removed_by_event_id` = the absorbed incident's event).
   3. Insert new links on the survivor (`added_by_event_id` = the survivor's event).
   4. Set the absorbed incident's `status = merged` and `merged_into_id` = the survivor.
9. **Recalculate** the cached fields for every affected open incident, then call `PriorityManager.recalculate(session, affected_ids)`.

**`split(incident_id, report_ids, actor)`:**
- Takes the type lock.
- Checks that every listed report is an active member and that at least one member stays behind (otherwise it fails with `SPLIT_WOULD_EMPTY_INCIDENT`).
- Creates a new incident with a `create` event (reason `split`) and a `split` event on the source incident.
- Moves the links: soft-delete them on the source and add them to the new incident.
- Writes `merge_blocks` for every (moved report, remaining report) pair.
- Recalculates both incidents.

**`undo(event_id, actor)`:** this is a split of exactly the reports that merge event brought in.
- **A report-joined merge:** the reports that are still active members whose link has `added_by_event_id = event_id` are split out into a **new** incident.
- **An incident-absorbed merge:** the absorbed incident is **reopened** (`status = open`, `merged_into_id = NULL`), and the moved reports that are still in the survivor return to it.
- Either way, it writes an `undo` event with `reverses_event_id`, writes `merge_blocks` between the moved and remaining reports, and recalculates.
- **Reports already split off by a later action are skipped.** If none are left, it fails with `NOTHING_TO_UNDO`.
- **Undoing an undo isn't supported.** A dispatcher who changes their mind can't re-merge (see *Open questions*).

**Cached field recalculation** (active members only):
- **`centroid`:** `ST_Centroid(ST_Collect(location::geometry))::geography` of the members that have a location. It's `NULL` if none do.
- **`radius_m`:** `max(MERGE_MIN_RADIUS_M, max over members of (distance(centroid, m) + m.location_accuracy_m))`, so the map's uncertainty circle covers every report and its GPS error.
- **`damage_type`:** the most common type among the members' current extractions. Ties go to the most recent report. It's `NULL` if all members are unclassified.
- **`report_count`:** the number of active links.

## Concurrency

- **The lock:** `pg_advisory_xact_lock(hashtext('merge:' || damage_type))`. The lock is released automatically when the transaction ends.
  - Unclassified, no-location and low-confidence placements never merge, so they skip the lock.
  - `split` and `undo` take the lock for the **incident's** damage type.
- **Why one lock per type:** incidents of different types can never merge, so different types run in parallel. The work done while holding the lock is a few indexed queries (well under 100 ms), so running one at a time per type is fine at 500 reports. The slow model call happens **before** the transaction (in Feature 3), never while the lock is held.
- **Two reports of the same tree at the same moment:** the second waits for the lock, then sees the first's new incident as a candidate and merges into it. Without the lock, both would find no candidate and create two incidents.
- **A safety net:** the unique active-link index on `incident_reports.report_id` rejects any double placement that slips through.

---

## API Changes

None in this feature. The internal interface is listed below. Feature 7 makes `split` and `undo` available through the API.

```python
class MergeManager(Protocol):
    def place(self, session, report_id: UUID, extraction_id: UUID | None) -> PlacementResult: ...
    def split(self, session, incident_id: UUID, report_ids: list[UUID], actor: Actor) -> SplitResult: ...
    def undo(self, session, event_id: UUID, actor: Actor) -> SplitResult: ...
```

Error codes for Feature 7 to map to HTTP responses: `INCIDENT_NOT_FOUND`, `REPORT_NOT_IN_INCIDENT`, `SPLIT_WOULD_EMPTY_INCIDENT`, `EVENT_NOT_UNDOABLE` (not a merge event), `NOTHING_TO_UNDO`.

## UI Changes

None in this feature. Feature 7 shows the evidence, for example: "Merged: 34 m apart · 91% similar · 7 min apart."

---

## Edge Cases

1. **Two reports of the same tree arrive at once.** The type lock makes them run one after the other, so the second merges into the first.
2. **A report is close to two incidents that the dispatcher split apart.** It may join one of them, but the cross-incident block stops the two being merged back together.
3. **A long flooded street.** Distance is measured to the nearest member report, so incidents can spread along the street as new reports arrive. (The risk of joining things up too far is covered by the time window and similarity check, and measured by the precision target.)
4. **A report has no location** (location denied, no EXIF, no landmark). It becomes a standalone incident with reason `no_location` and is never auto-merged.
5. **Low confidence** (a photo that isn't damage). It becomes a standalone incident with reason `low_confidence`, so one bad extraction can't pull reports together.
6. **Members were embedded with different models.** They can't pass the similarity check, so they don't merge. This is the safe result.
7. **An identical resubmission** (the same `content_hash`). It gets the same embedding (similarity 1.0) and the same location, so it merges as expected, because the report is still a separate submission.
8. **A new report lands where an incident was closed.** Closed incidents aren't candidates, so it becomes a new incident (with the optional `near_closed_incident_id` hint).
9. **Undoing an old merge after later merges into the same incident.** Only that event's reports that are still members move out. Later merges are untouched.
10. **Undoing a merge whose reports were all split off already.** It fails with `NOTHING_TO_UNDO` and changes nothing.
11. **A split that would leave the source empty.** It's rejected (`SPLIT_WOULD_EMPTY_INCIDENT`). Moving every report would only rename the incident.
12. **An absorbed incident has a work order** (Feature 8). The survivor keeps its own; Feature 8 decides what happens to the absorbed incident's work order. Reopening on undo returns it.
13. **Clock differences.** All time comparisons use `created_at`, the server's time, never `submitted_at`.

---

## Testing Criteria

All tests run against the real PostGIS and pgvector test database, with fixed embeddings.

### Happy path
- Two reports of the same type 40 m apart, 10 minutes apart, with similarity 0.9 → one incident, 2 links, and a `merge` event whose evidence values match.
- Reports 400 m apart, or of different types, or 20 hours apart, or with similarity 0.5 → two incidents. Each `create` event records the check that failed.
- A report that passes for incidents A and B (no blocks) → B is absorbed into A (A has more reports). B is `merged` with `merged_into_id = A`, both have events, and the links moved.
- Cached fields after a merge: the centroid lies between the members, the radius covers each member plus its GPS accuracy, and `report_count` is correct.

### Edge cases
- Split 1 report out of 3 → a new incident, 2 block pairs, and the next report near both doesn't bring them back together.
- Undo a report-joined merge → those reports go to a new incident, with blocks written. Undo an incident-absorbed merge → B is reopened with its original reports.
- Undo after a later split already took those reports → `NOTHING_TO_UNDO`.
- Two threads place reports for the same spot at the same moment → exactly one incident (repeated 20 times to catch timing-dependent failures).
- No-location and low-confidence reports → standalone, and the type lock isn't taken.
- Mismatched `embedding_model` → no merge.
- A blocked pair inside a candidate → that incident is excluded. A block between two candidates → no absorption.
- Placing the same report twice → `already_placed`, with no new rows.

---

## Dependencies

- Feature 1: tables and indexes (the unique active-link index, GIST indexes on locations).
- Feature 3: `PlacementResult`, the `IncidentPipeline` hand-off, and current extractions with embeddings.
- Feature 6: `PriorityManager.recalculate` (the placeholder is used until Feature 6 lands).
- Feature 7 uses `split` and `undo`. Feature 9 tunes the thresholds.

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (≥ 90% precision, ≥ 80% recall, under 100 ms, never two incidents from simultaneous arrivals)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] No new tables; uses the Feature 1 columns as specified
- [x] Soft delete: links soft-deleted with an event reference; incidents never hard-deleted
- [x] No public API; internal interface and error codes defined (snake_case codes)
- [x] 13 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed

---

## Decisions made without asking

- **Distance measured to the nearest member report.** Alternative: distance to the incident centroid. Why: it handles long incidents like flooded streets, and the centroid can drift.
- **Candidates ranked by similarity first, then distance, then age.** Alternative: a weighted combined score. Why: easy to explain and tune, with one threshold per check.
- **Connecting incidents merge them (configurable).** Alternative: never merge two existing incidents. Why: a report sitting between two halves of one incident should combine them, and recall needs it. The setting switches it off if precision suffers.
- **The survivor is the incident with the most reports.** Alternative: the winner. Why: keeps the longest-lived incident's ID and any linked work order.
- **One advisory lock per damage type.** Alternatives: grid-cell locks, or `SELECT ... FOR UPDATE`. Why: simplest correct choice, since types never merge with each other and the work under the lock is quick at this scale. Grid cells would add edge cases at cell borders.
- **Split and undo logic lives in `MergeManager` (Feature 5), not Feature 7.** Alternative: in Feature 7. Why: one place for locking, events and blocks. **Flagged to the Feature 7 spec.**
- **Undoing an incident merge reopens the absorbed incident instead of creating a new one.** Alternative: always create a new incident. Why: keeps IDs and work order links stable. It's still "a split of exactly the reports that merge brought in", as decided.
- **Blocks are pairwise across the moved and remaining reports, and never removed.** Alternative: block at the incident level. Why: reports are the stable records, since incidents get merged and reopened.
- **Low-confidence and no-location reports never auto-merge.** Alternative: merge them by distance alone. Why: protects precision; the dispatcher can still see them.

## Open questions for the user

- Should undoing an undo ("re-merge") be supported in v1? The current answer is no; a merge has to happen through a new report.
- Are the defaults of 150 m, 12 h and 0.75 similarity reasonable starting points? Feature 9 will tune them, but a downed line along a street may want a larger distance than a fallen tree.

---

## Reconciliation (2026-12-22)

See `_shared-contracts.md` → *Cross-spec resolutions*. Where this spec says otherwise, these win:

- **R1:** after taking the type lock, also lock the affected `incidents` rows `FOR UPDATE` in ascending ID order, check `expected_version` on dispatcher calls, and increase `version`.
- **R3:** the time window and the oldest-first tie-break use `received_at`, not `created_at`.
- **R4:** read locations from the `report_effective_locations` view, not `reports.location`.
- Merge evidence must include `report_ids` and `absorbed_incident_id` (needed by Feature 7). Only `open` incidents are merge candidates.

---

## Open questions resolved (2026-12-22)

The user accepted the defaults. See `_shared-contracts.md` → *User decisions*.

- D7: 150 m, 12 h and 0.75 accepted as starting values.
- D6: undoing an undo is deferred.
