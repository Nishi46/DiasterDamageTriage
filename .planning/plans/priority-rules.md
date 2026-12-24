# Plan: priority-rules

**Spec**: .planning/specs/priority-rules.md
**Epic**: disaster-damage-triage (Feature 6)
**Created**: 2026-12-23
**Status**: draft
**Mode**: backend, plus one optional frontend touch (task 15)

> **Reconciled by the lead (2026-12-23).** Where this note and the text below differ, this note wins (contracts R13):
> - **One confidence setting:** `EXTRACTION_MIN_CONFIDENCE` (D9, default 0.4). There is no `MERGE_MIN_CONFIDENCE`.
> - **Low-confidence placement:** week-2 task 1.3 passes the extraction ID to `place`, so the evidence says `low_confidence`. The report is placed as unclassified and is never a merge candidate by type.
> - **Low-confidence members in ranking:** they add the report count and `people_in_danger` (the 911 notice leans safe), but **no hazards and no severity**, because those come from the same doubtful run (the deer photo came back as `fallen_tree`).
> - **Who calls `recalculate`:** the merge manager calls it once per operation with every changed incident; `DefaultIncidentPipeline` no longer calls it.
> - **Build order:** week-2 phase 1, then Feature 5 (which lands `build_pipeline` with `NoopPriorityManager`), then Feature 6 (which swaps in `DefaultPriorityManager` in the same place). Feature 6 task 11 waits for Feature 5; if Feature 5 slips, task 11 moves to week 3 and edge cases 4–6 rely on the factory-based manager tests.
> - **Current extraction:** one rule everywhere, newest `created_at`, then `id` DESC (week-2 task 1.9 fixes `ExtractionRepository.current_for_report`).
> - **Optional tasks:** task 15 (drop the "+0" next to informational reasons in the preview) may touch the frontend; it is the first thing cut. Task 16 (`explain`) is cut for week 2.
> - **Recompute events** carry `evidence.reason = "rules_recomputed"`; Feature 7's history view tells them apart from close and reopen by that field.

The spec and `_shared-contracts.md` bind. Where they differ, these win:
- **R3:** priority ties go to the oldest `received_at` of the incident's active reports, then `id`. The spec's `created_at ASC` is superseded. The list query already sorts this way (`incident_read_repository._order_by`).
- **R12:** `priority` NULL means "Not ranked yet". After Feature 6, every open incident that has been through `recalculate` has a number (see decision 1).
- **D7:** the v1 weights are accepted as written, and `people_in_danger` adds 0 points.
- **D9:** an extraction whose `confidence` is below `EXTRACTION_MIN_CONFIDENCE` is treated as unclassified (see decision 2).

This plan builds on the code as it is after week 1 and phase 1 of week 2:
- `PriorityManager.recalculate(session, incident_ids)` (in `app/domain/placement.py`, though Q7 may move the module) runs in the caller's transaction and never commits.
- `NoopPriorityManager` is wired in `app/worker/wiring.py::build_pipeline`.
- `IncidentRepository.set_priority` exists.
- The API's `get_priority_scale()` in `app/api/deps.py` returns `DefaultPriorityScale()` (max 100), with a comment saying Feature 6 swaps it.

---

## `status_change` needs no migration

`EventKind.STATUS_CHANGE` already exists in `app/domain/enums.py`. Migration 0003's `ck_incident_events_kind` CHECK already allows `'status_change'` (contracts R8 moved it into Feature 1), and `app/models/incidents.py` mirrors it, so `test_model_drift.py` already covers it. **Feature 6 adds no migration and takes no number.** The `status_change` row this feature writes is only the one from `recompute`. Its evidence is `{"reason": "rules_recomputed", "rules_version", "priority_from", "priority_to"}`, and Feature 7's history view must tell it apart from a close or reopen by `evidence.reason` (question 3).

---

## Architecture

| Component | File | New or changed | Role |
|---|---|---|---|
| Rules file | `backend/app/priority/rules.yaml` | new | The D7 v1 weights, exactly as the spec's YAML |
| Rules schema and loader | `backend/app/priority/rules.py` | new | Pydantic models (`extra="forbid"`), `load_rules(path) -> PriorityRules`, `PriorityRulesError` |
| Facts | `backend/app/priority/facts.py` | new | `MemberFacts`, `IncidentFacts`, pure `build_facts(...)` |
| Scoring | `backend/app/priority/scoring.py` | new | Pure `score(facts, rules) -> tuple[int, list[Reason]]` |
| Ranking and eval hook | `backend/app/priority/ranking.py` | new | `RankKey`, pure `rank(...)` and `urgent_in_top_k(...)` for Feature 9 |
| Recompute command | `backend/app/priority/recompute.py` | new | `python -m app.priority.recompute` |
| Explain command (nice to have) | `backend/app/priority/explain.py` | new | `python -m app.priority.explain --incident-id ...` |
| Repository | `backend/app/repositories/priority_repository.py` | new | Members and current extractions in batches, open-incident pages, row locks |
| Manager | `backend/app/managers/priority_manager.py` | new | `DefaultPriorityManager.recalculate` and `recompute_all` |
| Settings | `backend/app/config.py` | changed | `priority_rules_path` |
| Worker wiring | `backend/app/worker/wiring.py` | changed | Swaps `NoopPriorityManager` for `DefaultPriorityManager` |
| API wiring | `backend/app/main.py`, `backend/app/api/deps.py` | changed | Load the rules in `create_app`; `get_priority_scale` returns the rules' `max_score` |
| Placeholder | `backend/app/managers/incident_pipeline.py` | changed | Delete `NoopPriorityManager` (task 9) |
| Seed | `backend/app/scripts/seed.py` | changed | Seeded priorities come from the rules, not hand-written numbers |
| Dependencies | `backend/pyproject.toml`, `backend/uv.lock` | changed | `pyyaml` (only transitive today) and `types-PyYAML` (dev, for mypy strict) |
| Make target | `Makefile`, `CLAUDE.md` | changed | `make recompute`, plus a row in the commands table |

Layering: the `app/priority/*` modules other than the two commands are pure (no session, settings or clock). The manager is the only code that combines the repository with the scoring. The commands are composition roots, like `app/worker/main.py`.

---

## How the facts are built (`build_facts`)

The input is the incident's cached `damage_type`, its active members, and the threshold `min_confidence` (the D9 setting, passed in so `build_facts` stays pure). Each member is a `MemberFacts(report_id, output: ExtractionOutput | None)`, where `output` comes from the member's current extraction: its newest succeeded row.

Each member falls into one of three groups:

| Member | Rule | Contributes |
|---|---|---|
| **Confident** | succeeded and `confidence >= min_confidence` | everything: severity, hazards, water depth, `people_in_danger`, confidence, count |
| **Low confidence (D9)** | succeeded and `confidence < min_confidence` | hazards, water depth, `people_in_danger`, confidence, count. **Not severity.** |
| **Failed** | no succeeded extraction | the report count only |

The four facts that combine members work like this:
- **Type:** always the incident's cached `damage_type`. Feature 5 never sets it from a low-confidence member, so `build_facts` doesn't read a member's type at all.
- **Hazards:** for each of the four booleans, the count of members that report it. The count's denominator is `report_count`, the number of all active members.
- **`low_confidence`** (for `LOW_CONFIDENCE`): at least one succeeded extraction, and every succeeded extraction is below `min_confidence`. This replaces the spec's "every classified member below `MERGE_MIN_CONFIDENCE`" (decision 3).
- **`has_unclassified_member`:** set when any member is failed or low-confidence. It's kept because the spec requires it, and `explain` prints it. No v1 rule reads it.

## How the reasons are emitted (`score`)

| Fact | Reason | Points |
|---|---|---|
| `damage_type` set | `TYPE_<NAME>`, with the label from the frontend's `DAMAGE_TYPE_LABEL` ("Downed line or pole" and so on) | `base_by_type` |
| `damage_type` NULL | `NEEDS_REVIEW` | 20 |
| a hazard count ≥ 1 | e.g. `ROAD_BLOCKED`. The label gets " (k of n reports)" only when n > 1 | hazard points, once |
| worst water depth `shallow` / `deep` | `SHALLOW_WATER` / `DEEP_WATER` | 5 / 20 |
| max severity | `SEVERITY_HIGH` / `SEVERITY_MEDIUM`. **`SEVERITY_LOW` (0) is omitted** (decision 5) | 15 / 8 |
| n > 1 | `MULTIPLE_REPORTS`, "{n} reports of this incident" | min(3·(n−1), 12) |
| `low_confidence` | `LOW_CONFIDENCE` | 0, informational |
| `people_in_danger` | `PEOPLE_IN_DANGER` | 0, informational |
| `near_sensitive_site.enabled` | never in v1 (the schema rejects `true`, decision 7) | — |

- The priority is `min(max_score, sum)`.
- The sort key is `(is_informational, -points, code)`, so informational reasons come last and ties are broken by code. That makes the order deterministic.
- Each code appears at most once, which the frontend relies on: it uses `key={reason.code}`.

Checks against the spec:
- First report (medium severity, no hazards): 10 + 8 = **18**.
- After the second report (high severity, road blocked, 2 reports): 10 + 25 + 15 + 3 = **53**. The road-blocked label reads "Road is blocked (1 of 2 reports)", which matches the spec's API fragment.

---

## Tasks

Write the tests first in every task. "Tests" lists what the test file asserts.

### Phase A: rules (sequential)

**1. Dependencies.** Files: `backend/pyproject.toml`, `backend/uv.lock` (with `uv add pyyaml` and `uv add --dev types-PyYAML`).
Tests: none; `make lint` passes with strict mypy.

**2. Rules schema, loader and v1 file.** Files: `app/priority/rules.py`, `app/priority/rules.yaml`, `tests/priority/test_rules.py`.
- `load_rules(path)` uses `yaml.safe_load` and `PriorityRules.model_validate`.
- Every error is raised as `PriorityRulesError(f"{path}: {dotted.field}: {message}")`.
- The validators:
  - `extra="forbid"` throughout;
  - points are `NonNegativeInt` and no more than `max_score`;
  - `1 <= max_score <= 100` (`PRIORITY_MAX`);
  - `base_by_type` keys are exactly the `DamageType` values, `severity` keys exactly the `Severity` values, `water_depth` keys exactly `{shallow, deep}`, and `hazards` keys exactly the boolean fields of `Hazards` (derived from the model, not copied);
  - codes are unique across the whole file and match `^[A-Z][A-Z0-9_]*$`;
  - `label_template` contains `{n}`, and `near_sensitive_site.label` contains `{place}`;
  - `near_sensitive_site.enabled` must be false;
  - `version` is non-empty.

Tests:
- The shipped file loads with exactly the D7 values (assert a few, e.g. `LIVE_WIRE` = 40 and `NEEDS_REVIEW` = 20).
- A parametrized table of bad files written to `tmp_path`, each asserting the message names the field:
  - an unknown top-level key;
  - an unknown hazard;
  - negative points;
  - `base_by_type` missing `flooding`;
  - a duplicate code;
  - a template without `{n}`;
  - `near_sensitive_site.enabled: true`;
  - `max_score: 150`;
  - YAML that doesn't parse;
  - a missing file;
  - an empty file.

**3. Rules setting.** Files: `app/config.py`, `tests/test_config.py`.
- Add `priority_rules_path: Path`, defaulting to the packaged `app/priority/rules.yaml` (resolved from `Path(__file__)`, not the working directory).
- Settings don't load the file. Loading happens at each composition root (tasks 9 and 10), so a settings test never depends on the rules.

Tests: the default path exists, and `PRIORITY_RULES_PATH` overrides it.

### Phase B: pure scoring (sequential within B; B can run in parallel with C's task 7)

**4. Facts.** Files: `app/priority/facts.py`, `tests/priority/test_facts.py`. No database is used; the tests build `ExtractionOutput` objects in memory.
Tests:
- Combining members: any member's hazard counts, and the counts are right ("1 of 4").
- Severity is the maximum over confident members only.
- Water depth is the worst value.
- A low-confidence member adds hazards and `people_in_danger` but not severity.
- A failed member adds only to the count.
- `low_confidence` is true for one 0.1 extraction, false when any member has ≥ `min_confidence` (0.4 exactly counts as confident), and false when there's no succeeded extraction at all.
- `people_in_danger` is set from a low-confidence member.
- Shuffling the members gives identical facts.

**5. Scoring.** Files: `app/priority/scoring.py`, `tests/priority/test_scoring.py`.
Tests:
- The worked example: 18, then 53, with the exact reason lists.
- The table in "How the reasons are emitted", one row per test case.
- An unclassified incident gives `NEEDS_REVIEW` = 20 and no `TYPE_*` reason.
- All flags at once gives 100, with the reasons summing to more than 100 and `is_capped(...)` true.
- Labels: "(1 of 4 reports)", and no suffix for a single report.
- Corroboration: 3 for 2 reports, and capped at 12 for 10 reports.
- `PEOPLE_IN_DANGER` and `LOW_CONFIDENCE` are worth 0, the score is equal with and without them, and they sort last.
- `SEVERITY_LOW` is omitted.
- Every result: the sum of the reasons equals the priority, or exceeds it when capped.
- `score` twice on the same input gives equal results.
- A modified `PriorityRules` (`model_copy`) changes the result, so the rules can be swapped.

**6. Ranking and eval hook.** Files: `app/priority/ranking.py`, `tests/priority/test_ranking.py`.
- `RankKey(incident_id, priority: int | None, oldest_received_at)`.
- `rank(keys) -> list[UUID]` sorts by priority descending with NULL last, then oldest `received_at` ascending, then `id`.
- `urgent_in_top_k(ranked, urgent_ids, k=10) -> int`.
- Feature 9 calls `build_facts`, `score` and `rank` with a rules file of its choice. For incidents in the database, it uses `PriorityRepository.member_facts` and `rank_keys` (task 7).

Tests:
- Ties at 100 go to the oldest.
- An equal priority and equal `received_at` fall back to `id`.
- NULL is last.
- `urgent_in_top_k` gives 9 when 9 of 10 urgent incidents are in the top 10.

### Phase C: database and manager (sequential)

**7. Repository.** Files: `app/repositories/priority_repository.py`, `tests/test_priority_repository.py`.

Methods:
- **`open_incidents(ids) -> dict[UUID, StoredPriority]`** (`damage_type`, `priority`, `reasons`). Only `status = 'open' AND deleted_at IS NULL`.
- **`member_facts(ids) -> dict[UUID, list[MemberFacts]]`**:
  - one query for the whole batch;
  - active links only (`incident_reports.deleted_at IS NULL`) to undeleted reports;
  - each member's newest succeeded extraction is found with `DISTINCT ON (report_id)`, ordered `created_at DESC, id DESC` (the same order the read repository's `_current_extraction_raw_output` uses; see question 6);
  - `raw_output` is parsed with `ExtractionOutput.model_validate`.
- **`lock_open(ids) -> list[UUID]`** takes `SELECT id … FOR UPDATE` in ascending `id` order (R1 step 2) and returns the IDs that are still open.
- **`open_incident_ids_after(after_id, limit)`** pages through open incidents by keyset, for `recompute`.
- **`rank_keys(ids)`** returns priority and oldest active `received_at`, for the eval hook.

Tests:
- A removed link is excluded.
- A soft-deleted report is excluded.
- The newest succeeded extraction is chosen over an older succeeded one and over a newer failed one.
- A member with only failed extractions gets `output=None`.
- Merged, closed and soft-deleted incidents are absent from `open_incidents`.
- Two incidents in one call give the right groups.
- `lock_open` skips a closed incident.

**8. `DefaultPriorityManager.recalculate`.** Files: `app/managers/priority_manager.py`, `app/repositories/incident_repository.py` (only if `set_priority` needs a per-incident variant; reuse `set_priority([id], ...)` if not), `tests/test_priority_manager.py`.
- The constructor takes `(rules: PriorityRules, min_confidence: float)`.
- `recalculate` first de-duplicates the IDs. It then reads `open_incidents` and `member_facts` and scores each incident. It writes only when `(priority, reasons)` differ from the stored values, so the `updated_at` trigger doesn't fire for nothing.
- It takes no locks of its own. The caller holds the R1 locks: Feature 5 for membership changes, Feature 7 for close and reopen.
- It never commits and writes no event. The caller's create, merge, split or undo event already reaches the map.
- It returns `list[PriorityChange(incident_id, before, after)]`, which `recompute` reuses. The protocol's `-> None` callers ignore the return value.

Tests:
- An open incident gets the score and reasons.
- A merged incident and a closed incident keep their old values exactly (edge case 5).
- An incident with NULL priority (week 1) gets a number.
- An unclassified incident with only a failed extraction gets `NEEDS_REVIEW` (20) and no type reason (edge case 1).
- A second call with no changes issues no `UPDATE`: `updated_at` is unchanged.
- An empty list does nothing.
- Duplicate IDs are scored once.
- A caller's rollback undoes the write (it doesn't commit).
- `people_in_danger` leaves the score unchanged and adds the informational reason (edge case 10).

**9. Worker wiring.** Files: `app/worker/wiring.py`, `app/managers/incident_pipeline.py` (delete `NoopPriorityManager` and its docstring line), `tests/test_worker_wiring.py`.
- `build_pipeline(settings)` loads the rules from `settings.priority_rules_path` and builds `DefaultPriorityManager(rules, settings.extraction_min_confidence)`.
- A `PriorityRulesError` is re-raised as `WorkerSettingsError`, so `main` exits with `EXIT_SETTINGS_ERROR` (2) and `restart: on-failure:3` gives up quickly (edge case 7).
- `test_incident_pipeline.py` tests that use `NoopPriorityManager` switch to a fake recorder.

Tests:
- The pipeline built from the settings uses `DefaultPriorityManager`.
- A bad rules path gives `WorkerSettingsError` with the field in the message.
- `main` exits with 2.

**Coordination:** Feature 5 swaps the merge argument of `build_pipeline` in the same function. Whichever lands second rebases. This task touches only the priority argument.

**10. API wiring.** Files: `app/main.py`, `app/api/deps.py`, `tests/test_priority_startup.py`.
- `create_app` calls `load_rules(settings.priority_rules_path)` and stores the rules on `app.state`. An invalid file raises before the app exists, so uvicorn won't start.
- `get_priority_scale` returns a `RulesPriorityScale(rules.max_score)`, so the API's `priority_capped` uses the same cap as the scoring.

Tests:
- `create_app` with a bad file raises `PriorityRulesError` naming the field.
- With a `max_score: 50` rules file, an incident whose reasons sum to 60 lists `priority_capped: true`.

**11. Pipeline integration through the merge engine.** Files: `tests/test_priority_pipeline.py` only. This task depends on Feature 5 having landed.

These tests go through `ExtractionManager` and the real `MergeManager`, with stubbed providers:
- The checkpoint: the first report gives 18, and the second report merged in gives 53 with "Road is blocked (1 of 2 reports)".
- A split moves away the road-blocked report, and both incidents are rescored in the same transaction (edge case 4).
- The absorbed incident keeps its last score (edge case 5).
- An undo that reopens the absorbed incident rescores it (edge case 6).
- A D9 0.1-confidence report ranks as `NEEDS_REVIEW` (20) with `LOW_CONFIDENCE`.

**12. `recompute` command.** Files: `app/managers/priority_manager.py` (`recompute_all`), `app/priority/recompute.py`, `tests/test_priority_recompute.py`.
- The manager pages through open incident IDs with `CHUNK_SIZE = 200` and a `MAX_CHUNKS` guard.
- Each chunk runs in its own transaction:
  - `lock_open(chunk)`, which takes row locks only, ascending, like close and reopen in R1;
  - `recalculate`;
  - for each `PriorityChange`, one `status_change` event (`actor=system`, evidence `{"reason": "rules_recomputed", "rules_version", "priority_from", "priority_to"}`).
- The command prints `rules v1: 312 open incidents, 47 changed` and exits with 2 on `PriorityRulesError`.
- Rules are loaded once per run, so the `rules_version` in the events is the one the scores used (edge case 8).
- Version handling: an incident counts as changed when its priority or its reasons change. Recomputing does not increment `incidents.version`, because membership didn't change (decision 8).

Tests:
- With a temporary rules file where `LIVE_WIRE` is 10, only the live-wire incidents change and get exactly one event each, with the right evidence.
- Unchanged incidents get no event.
- Merged and closed incidents are untouched, with no event.
- A second run writes 0 events.
- Week-1 NULL incidents get ranked and an event.
- A chunk boundary (`CHUNK_SIZE` monkeypatched to 2, with 5 incidents) still covers everything.
- An invalid file exits with 2 and writes nothing.

**13. Make target and docs.** Files: `Makefile` (`recompute:`), `CLAUDE.md` (a commands-table row, and a note that `make recompute` must run once after deploying Feature 6 to rank week-1 incidents).
Tests: none.

**14. Seed and list-order parity.** Files: `app/scripts/seed.py`, `tests/test_seed.py`, `tests/test_priority_ordering.py`.
- The seed writes the incidents with no hand-written priority, then calls `DefaultPriorityManager.recalculate` on them in the same transaction. This replaces the fake `LIVE_WIRE_RISK` and `WATER_ON_ROAD` codes, which match no rule.
- The parity test seeds incidents with equal priorities and different `received_at` values. It asserts that `IncidentQueryManager.list` order equals `rank(PriorityRepository.rank_keys(...))` (edge cases 2 and 9).

Tests:
- The seeded priorities equal `score()` of their facts.
- The seed is still idempotent.
- The SQL order and the Python order agree.

### Phase D: optional (cut first)

**15. Frontend: informational reasons in the preview** (needs the lead's yes; question 4). Files: `frontend/src/components/incidents/IncidentPreview.tsx`, its test, `frontend/src/test/incidentFixtures.ts`.
- Reasons worth 0 points show no "+0" in the points cell.
- The fixtures use real codes (`TYPE_FALLEN_TREE` in place of `FALLEN_TREE`, and no `SCHOOL_NEARBY`).

Tests: a 0-point reason renders its label with an empty points cell, and the total is unchanged.

**16. `explain` command.** Files: `app/priority/explain.py`, `tests/test_priority_explain.py`.
- It prints each member's group (confident, low confidence or failed), the `IncidentFacts`, each reason, and the stored versus freshly computed priority.

Tests: the output contains the facts and every reason for a seeded incident, and an unknown ID exits with 1.

---

## Parallel versus sequential

| Can run in parallel | Must be sequential |
|---|---|
| Task 7 (repository) alongside tasks 4–6 (pure) | 1 → 2 → 3 (the rules type feeds everything) |
| Task 15 (frontend) at any time after the lead agrees | 4 → 5 → 6 (`score` consumes `IncidentFacts`) |
| Task 16 after task 8 | 7 → 8 → 9 / 10 → 12 (`priority_manager.py` is touched by both 8 and 12) |
| Tasks 9 and 10 (different processes) | Task 11 after Feature 5's `place`, `split` and `undo` land |
| | Task 9 rebases on Feature 5's change to `build_pipeline` |

---

## Testing plan: spec edge cases

| # | Edge case | Test |
|---|---|---|
| 1 | Unclassified incident → `NEEDS_REVIEW` 20 | `test_scoring.py::test_unclassified_needs_review`, `test_priority_manager.py::test_failed_only_member_scores_needs_review` |
| 2 | Every flag at once → 100, capped; ties at 100 by age | `test_scoring.py::test_all_flags_capped_at_max`, `test_ranking.py::test_ties_at_max_go_to_oldest`, `test_priority_ordering.py::test_sql_order_matches_rank` |
| 3 | One wrong "live wire" in 4 reports → +40, "(1 of 4 reports)" | `test_facts.py::test_any_member_hazard_counts`, `test_scoring.py::test_hazard_label_shows_agreement` |
| 4 | Split removes the road-blocked report | `test_priority_pipeline.py::test_split_rescores_both_incidents` |
| 5 | Absorbed incident keeps its last score | `test_priority_manager.py::test_merged_and_closed_left_alone`, `test_priority_pipeline.py::test_absorbed_keeps_score` |
| 6 | Undo reopens the absorbed incident → rescored | `test_priority_pipeline.py::test_undo_rescores_reopened` |
| 7 | Invalid `rules.yaml` → the app and worker won't start, naming the field | `test_rules.py::test_invalid_rules_name_the_field[*]`, `test_priority_startup.py::test_bad_rules_stop_create_app`, `test_worker_wiring.py::test_bad_rules_exit_2` |
| 8 | Rules change while the worker runs; each event records `rules_version` | `test_priority_recompute.py::test_events_record_rules_version` (startup loading is covered by the wiring tests) |
| 9 | Equal priorities → stable order | `test_ranking.py::test_equal_priority_falls_back_to_received_then_id`, `test_priority_ordering.py::test_sql_order_matches_rank` |
| 10 | `people_in_danger` on a low incident → 0 points, informational | `test_scoring.py::test_people_in_danger_adds_no_points`, `test_priority_manager.py::test_people_in_danger_informational` |
| — | Worked example 18 → 53 | `test_scoring.py::test_demo_tree_example`, `test_priority_pipeline.py::test_second_report_raises_priority` |
| — | Deterministic | `test_scoring.py::test_score_is_deterministic`, `test_facts.py::test_member_order_irrelevant` |
| — | Recompute touches only the changed incidents | `test_priority_recompute.py::test_only_changed_get_events` |
| — | D9 low confidence | `test_facts.py::test_low_confidence_threshold_boundary`, `test_priority_pipeline.py::test_low_confidence_report_needs_review` |

No test calls a model API: task 11 uses the existing stub providers.

---

## Gate 2 checklist

- [x] Every must-have requirement maps to a task: 1 → task 5; 2 → task 4; 3 → tasks 2, 9, 10; 4 → task 8; 5 → tasks 9 and 11 (the Feature 5 call sites), with Features 7 and 8 calling `recalculate` after close and reopen; 6 → task 5; 7 → tasks 6 and 14; 8 → task 12.
- [x] Each task touches at most 3 files, and the tests come first.
- [x] No migration (`status_change` already exists in 0003 and the model).
- [x] Layering: commands → manager → repository. The scoring is pure, and the manager returns its own `PriorityChange` type.
- [x] R1 respected: `recalculate` takes no locks; `recompute` takes only ascending row locks.
- [x] R3, R12, D7 and D9 applied as stated at the top.
- [x] The reason format `{code, label, points}` matches `frontend/src/types/incident.ts`. `priority_capped` is still worked out in the read layer.
- [x] The eval hook is pure and its rules can be swapped (task 6).
- [x] Every spec edge case has a named test.

---

## Decisions made without asking

1. **Incidents with no usable extraction get a score, not NULL.** An incident whose members all failed, or all fell below the D9 threshold, scores `NEEDS_REVIEW` (20), plus corroboration if it has several reports, plus `LOW_CONFIDENCE` in the D9 case.
   - **Why:** spec edge case 1 and its decision ("an incident the system couldn't read still needs a human") say so explicitly. R12's NULL means "not ranked *yet*", the state before Feature 6 ran. Every incident is placed only after its extraction has finished (succeeded, or failed for the last time), so "not ranked yet" never applies once `recalculate` has run.
   - **Where NULL remains:** only in incidents nobody has recalculated, which `make recompute` clears.
2. **Low-confidence (D9) members add hazards, water depth and `people_in_danger`, but not severity or type.**
   - **Why:** hazards and the emergency flag don't depend on the type, and the spec deliberately over-ranks a possible live wire, with the "(k of n)" label and `LOW_CONFIDENCE` to show the doubt. Severity, by contrast, is graded against the type the model guessed ("high-severity fallen tree" means nothing if it's a deer).
   - **What remains possible:** a 0.1-confidence photo claiming a live wire scores 20 + 40 = 60.
3. **`LOW_CONFIDENCE` uses the D9 setting `EXTRACTION_MIN_CONFIDENCE`, and fires when every succeeded extraction is below it.** Under D9, a "classified member" below the threshold can't exist, so the spec's rule ("every classified member below `MERGE_MIN_CONFIDENCE`") could never fire. Both settings default to 0.4.
4. **The hazard denominator is all active members**, failed ones included, so "(1 of 3 reports)" agrees with "3 reports of this incident". The suffix is dropped for a single report ("Road is blocked", not "(1 of 1 reports)").
5. **0-point scored reasons (`SEVERITY_LOW`, and any weight tuned to 0) are omitted.** Only the two informational reasons appear with 0 points. A "+0 Rated low severity" row would be noise.
6. **The type-reason labels live in code** (a `DamageType` → label map that matches the frontend's `DAMAGE_TYPE_LABEL`), because the spec's YAML gives only points for each type. The weights stay in YAML.
7. **`near_sensitive_site.enabled: true` is a startup error until Feature 13**, rather than silently doing nothing.
8. **Recalculating doesn't increment `incidents.version`.** The version guards membership edits (R1 step 4). Bumping it on a rescore would make a dispatcher's split fail with a stale version just because the rules changed.
9. **"Changed" in `recompute` means the priority or the reasons changed**, not just the priority. A reasons-only change (for example a relabel) must still reach the map, and the map only updates through events.
10. **Writes happen only when the values differ**, so the `updated_at` trigger and the "updated" sort don't churn on every placement.
11. **`pyyaml` becomes a direct dependency.** Today it's only transitive.

---

## Questions for the lead

1. **Decision 2:** do you agree that low-confidence members add hazards but not severity? The alternative is that they contribute nothing but the count and `people_in_danger`, which is safer against a deer photo that claims a live wire.
2. **Should `MERGE_MIN_CONFIDENCE` (Feature 5's spec) and `EXTRACTION_MIN_CONFIDENCE` (D9) be one setting?** Both default to 0.4. If they drift apart, a report could be typed but unmergeable, or the reverse. I read the D9 one.
3. **Feature 7's history view:** it must tell a `status_change` with `evidence.reason = "rules_recomputed"` apart from a close or reopen (`{from, to, reason, note, actor_name}`). Can you note this in Feature 7's plan?
4. **Task 15:** may Feature 6 touch the frontend preview to show informational reasons without "+0"? Otherwise the preview reads "Possible emergency — advise 911 +0", next to the emergency flag that already shows. If not, it's left as is; nothing breaks.
5. **Task 11 depends on Feature 5's `split` and `undo`.** If Feature 5 slips, should task 11 be deferred with edge cases 4–6 covered only by the manager tests, which build those states with factories?
6. **The current extraction has two tie-breaks in the code.** `ExtractionRepository.current_for_report` orders by `created_at DESC, id ASC`, while the read repository's `_current_extraction_raw_output` uses `id DESC`. Rows inserted in one transaction share `now()`, so they tie. This plan uses `id DESC`. Should `current_for_report` be fixed to match (a phase 1 or Feature 5 task)?
