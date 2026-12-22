# Spec: priority-rules

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 6)

---

## Problem

A dispatcher with 80 open incidents and 3 crews has to decide what to fix first, and has to be able to justify that choice. A model's opinion can't be audited and can change from one run to the next. The ranking needs to be deterministic, explainable, and adjustable without changing code, and it has to update the moment an incident gains or loses reports.

## Goal

- Every open incident has a `priority` from 0 to 100 and a list of plain-language `priority_reasons` whose points add up to that priority, before the 100 cap is applied.
- On the Feature 9 eval set, at least 9 of the 10 incidents labeled urgent appear in the top 10.
- Running the scoring twice on the same incident gives identical results.
- Changing a weight means editing the YAML file and running one command; no code changes.

## User Stories

- As the **dispatcher**, I see the incidents ranked by priority, each with a short list of reasons ("Live wire reported +40 · Road is blocked (2 of 3 reports) +25").
- As the **dispatcher**, when a second report says the road is blocked, I watch that incident move up the list immediately.
- As the **developer**, I can change the weights in YAML, recalculate every incident, and re-run the evals to see the effect on top-10 urgent recall.

## Requirements

### Must have
1. **A pure scoring function** `score(facts: IncidentFacts, rules: PriorityRules) -> tuple[int, list[Reason]]`. It does no input or output, has no randomness and doesn't read the clock.
2. **`IncidentFacts`** are built from the incident's active members and each member's current extraction: damage type, highest severity, counts of each hazard, worst `water_depth`, report count, confidence values, `people_in_danger` and whether any member is unclassified.
3. **Rules come from `backend/app/priority/rules.yaml`,** checked against a Pydantic schema at startup. An invalid file stops the app from starting.
4. **`DefaultPriorityManager.recalculate(session, incident_ids)`** replaces `NoopPriorityManager` (from the Feature 3 spec). It runs inside the caller's transaction and writes `priority` and `priority_reasons` for open incidents. Merged and closed incidents keep their last values and are left alone.
5. **Called after every incident change:** `place`, absorption, `split` and `undo` (from Feature 5), and any status change (Features 7 and 8).
6. **Reasons follow the contract:** `[{code, label, points}]`, sorted by points (highest first). 0-point informational reasons come last.
7. **A fixed ranking order** used by every list query (Feature 4): `ORDER BY priority DESC, created_at ASC, id ASC`.
8. **A command,** `python -m app.priority.recompute`, that recalculates every open incident after a rules change and writes a `status_change` event with `{"reason": "rules_recomputed", "rules_version": ...}` for each incident whose priority changed, so the map updates through the event stream.

### Nice to have
- A command, `python -m app.priority.explain --incident-id ...`, that prints the facts and each rule's result.
- `NEAR_SENSITIVE_SITE`, which is defined but switched off (see the rules table).

### Out of scope
- Any LLM involvement in scoring. The model never sees or sets the priority.
- Priority that changes with time (for example, raising the priority of incidents that have waited a long time). See *Decisions*.
- Crew availability and routing (marked "Later" in the scope doc).
- Changing the ranking for `people_in_danger`. That's shown as an informational reason only, per the contract.

---

## Data Model

No new columns. This feature writes the existing `incidents.priority` (INTEGER, 0–100) and `incidents.priority_reasons` (JSONB) defined in Feature 1.

**A flagged addition to the shared contract:** a new `EventKind` value, `status_change`, used only by the recalculation command here and by status changes in Features 7 and 8. The contract allows it but requires it to be flagged.

## Rules (v1 defaults in `rules.yaml`)

```yaml
version: "v1"
base_by_type:            # one reason: TYPE_<NAME>
  downed_line: 25
  flooding: 15
  fallen_tree: 10
  road_damage: 10
hazards:
  live_wire:        { code: LIVE_WIRE,        label: "Live wire reported",       points: 40 }
  road_blocked:     { code: ROAD_BLOCKED,     label: "Road is blocked",          points: 25 }
  structure_hit:    { code: STRUCTURE_HIT,    label: "Building or structure hit", points: 20 }
  vehicle_involved: { code: VEHICLE_INVOLVED, label: "Vehicle involved",         points: 15 }
water_depth:
  deep:    { code: DEEP_WATER,    label: "Deep water",    points: 20 }
  shallow: { code: SHALLOW_WATER, label: "Shallow water", points: 5 }
severity:                # max across members
  high:   { code: SEVERITY_HIGH,   label: "Rated high severity",   points: 15 }
  medium: { code: SEVERITY_MEDIUM, label: "Rated medium severity", points: 8 }
  low:    { code: SEVERITY_LOW,    label: "Rated low severity",    points: 0 }
corroboration:           # extra reports beyond the first
  code: MULTIPLE_REPORTS
  label_template: "{n} reports of this incident"
  points_per_extra_report: 3
  max_points: 12
unclassified:
  code: NEEDS_REVIEW
  label: "Couldn't classify automatically — needs review"
  points: 20
informational:           # always 0 points
  low_confidence:   { code: LOW_CONFIDENCE,   label: "Low confidence — check photos" }
  people_in_danger: { code: PEOPLE_IN_DANGER, label: "Possible emergency — advise 911" }
near_sensitive_site:     # disabled until POI data exists (Feature 13)
  enabled: false
  code: NEAR_SENSITIVE_SITE
  label: "Near {place}"
  points: 10
  radius_m: 200
max_score: 100
```

**How the facts are combined across member reports:**
- **Hazards:** a hazard counts if **any** member reports it. Its label shows how many agreed, for example "Road is blocked (2 of 3 reports)", so one doubtful extraction is easy to spot. Points aren't multiplied by the number of reports.
- **Severity and water depth:** the highest value across members.
- **Type:** the incident's cached `damage_type`. An unclassified incident (`NULL` type) gets `NEEDS_REVIEW` instead of a type base score.
- **Low confidence:** `LOW_CONFIDENCE` is added when **every** classified member has a confidence below `MERGE_MIN_CONFIDENCE`.
- **People in danger:** `PEOPLE_IN_DANGER` is added when any member has `people_in_danger = true`. It's worth 0 points.
- **The cap:** `priority = min(max_score, sum(points))`. If the cap applies, the reasons still show the full points, and the dispatcher sees "100 (capped)". Feature 4 and Feature 7 render that.

**Worked example** (the demo's tree): a fallen tree (10) + road blocked (25) + high severity (15) + 2 reports (3) = **53**, up from 25 when only the first report (photo only, medium severity, no road blocked) had arrived: 10 + 8 + 0 + 0 = 18. *Check against the demo: the priority must visibly rise after the second report, and it does.*

---

## API Changes

No new endpoints. `priority` and `priority_reasons` appear in the incident responses defined by Features 4 and 7. Example fragment:

```json
{
  "priority": 53,
  "priority_capped": false,
  "priority_reasons": [
    { "code": "ROAD_BLOCKED", "label": "Road is blocked (1 of 2 reports)", "points": 25 },
    { "code": "SEVERITY_HIGH", "label": "Rated high severity", "points": 15 },
    { "code": "TYPE_FALLEN_TREE", "label": "Fallen tree", "points": 10 },
    { "code": "MULTIPLE_REPORTS", "label": "2 reports of this incident", "points": 3 }
  ]
}
```

`priority_capped` is worked out in the response layer (`sum(points) > max_score`). It isn't stored.

## UI Changes

None in this feature. Features 4 and 7 render the score, the reasons and the 911 notice.

---

## Edge Cases

1. **An unclassified incident** (extraction failed). It gets `NEEDS_REVIEW` (20 points), so it's visible in the middle of the list instead of buried at 0.
2. **Every flag at once.** The score is capped at 100. Ties at 100 are broken by age, oldest first.
3. **One wrong extraction says "live wire"** in an incident of 4 reports. It still scores 40 points, but the label "(1 of 4 reports)" signals the doubt. Over-ranking is deliberate here: a missed live wire is worse than a false alarm.
4. **A split takes away the report that claimed "road blocked".** Both incidents are recalculated in the same transaction, so the old incident drops and the new one rises.
5. **An absorbed incident.** It isn't recalculated (it's `merged`), and its last score is kept for the history view. Only the survivor is recalculated.
6. **An undo reopens an absorbed incident.** It's open again, so it's recalculated.
7. **An invalid `rules.yaml`** (unknown key, negative points, missing type). The app and worker refuse to start, and the error names the bad field.
8. **The rules version changes while the worker is running.** Rules are loaded at startup, so the change applies only after a restart plus `recompute`. Each `recompute` event records which `rules_version` was used.
9. **Equal priorities.** The order is fixed: oldest `created_at` first, then `id`, so the list never shuffles between refreshes.
10. **`people_in_danger` on a low-priority incident.** The 0-point informational reason is shown and the rank is unchanged, per the contract.

---

## Testing Criteria

### Happy path
- Unit-test `score()` over a table of facts, including the worked example (18 → 53).
- The reasons are sorted by points with informational reasons last, and their points add up to the priority (or above it, when capped).
- `recalculate` after a merge, inside the transaction, updates the survivor's `priority` and `priority_reasons`.
- `recompute` with changed weights updates only the incidents whose priority changed, and writes a `status_change` event for each of them.

### Edge cases
- An unclassified incident → `NEEDS_REVIEW` = 20.
- All flags at once → 100, with `priority_capped` true.
- Hazard counts are labeled correctly ("1 of 4").
- `people_in_danger` doesn't change the score.
- An invalid YAML file → the app won't start, with a clear message.
- Running `score()` twice → identical results.
- Equal priorities → the list order is stable.

### Eval hook
- Feature 9 runs the scoring over the labeled incidents and reports how many of the 10 labeled urgent incidents land in the top 10. This spec only guarantees the function is pure and the rules can be swapped.

---

## Dependencies

- Feature 1: incident columns.
- Feature 3: the extraction contract fields and the `PriorityManager` slot in the `IncidentPipeline`.
- Feature 5: recalculation calls after every placement, split and undo.
- Feature 13 (optional): POI data for `NEAR_SENSITIVE_SITE`.
- Feature 9: measures the top-10 urgent target and guides weight tuning.

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (9 of 10 urgent in the top 10, deterministic, rules changeable without code)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] No new columns; one flagged `EventKind` addition
- [x] Soft delete not applicable (writes cached columns only)
- [x] Response fragment uses snake_case and follows the contract's reason format
- [x] 10 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed

---

## Decisions made without asking

- **Additive points from YAML, capped at 100.** Alternative: multiplying weights, or a learned model. Why: the points add up to the score and can be read directly off the reasons.
- **No time-based priority in v1.** Alternative: add points the longer an incident waits. Why: it would need regular recalculation without events, make evals depend on the clock, and break the guarantee that the same input gives the same result. Fairness is handled by ties going to the oldest incident.
- **Any member's hazard counts, labeled with how many agreed.** Alternative: require most members to agree. Why: a missed live wire costs far more than a false alarm, and the count label lets the dispatcher see the doubt.
- **Unclassified incidents get a fixed 20 (`NEEDS_REVIEW`).** Alternative: 0. Why: an incident the system couldn't read still needs a human to look at it.
- **Ties go to the oldest first, then to `id`.** Alternative: highest severity first. Why: severity is already part of the score. Age is fair and keeps the order stable.
- **`NEAR_SENSITIVE_SITE` is defined but switched off.** Alternative: drop it. Why: it needs POI data that only arrives with Feature 13.
- **New `EventKind.status_change` for recalculations and status changes.** Alternative: no event. Why: live map updates follow `incident_events`, so a score change without an event would never reach the map. **Flagged as a contract addition.**
- **Rules are loaded at startup, not reloaded while running.** Alternative: watch the file for changes. Why: simpler and predictable, since a recalculation is needed anyway.

## Open questions for the user

- Do the v1 weights match your intuition? In particular, is a downed line's base score (25) higher than a blocked road's (25 points for the hazard) in the right order?
- Should `people_in_danger` add a small number of points, as a practical choice, despite the "never change the ranking" rule? The contract currently says no.

---

## Reconciliation (2026-12-22)

See `_shared-contracts.md` → *Cross-spec resolutions*. Where this spec says otherwise, these win:

- **R3:** ties go to the oldest `received_at`, then `id`.

---

## Open questions resolved (2026-12-22)

The user accepted the defaults. See `_shared-contracts.md` → *User decisions*.

- D7: the starting weights are accepted, and `people_in_danger` adds no points.
