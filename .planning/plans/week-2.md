# Week 2: merging and ranking first

**Decided**: 2026-12-23 (option A: merging and ranking first; the rest of Features 2–4 moves to week 3)
**Builds on**: [week-1-slice](week-1-slice.md) (its tiers still name every deferred task)
**Plans**: [extraction-worker](extraction-worker.md) for phase 1 · [merge-engine](merge-engine.md) for phase 2 · [priority-rules](priority-rules.md) for phase 3
**Contracts**: `_shared-contracts.md` R1–R12 and D1–D9 still bind.

## Goal

Two phone reports of the same fallen tree, sent a few minutes apart from the same block, end up as **one incident** on `/dispatch`, with a priority number and its reasons ("Fallen tree · road blocked · 2 reports"). The priority visibly rises when the second report arrives. A photo with no damage lands as unclassified and is never merged by type.

Before any of that, the free Gemini quota is protected: a bad key fails at once, and a spent daily budget pauses extraction instead of burning retries.

Like the week-1 slice, this file decides **order only**. What each task does comes from its plan and the contracts.

## Why this order

- Merging and ranking are the project's core. Three of the five evaluation targets measure them (merge precision and recall, urgent incidents in the top 10), and week 3 needs them in place before the evals and the 500-report replay.
- The 5-second refresh from week 1 is enough for a demo of merging and ranking. The live stream and held list updates matter once the replay floods the list, so they come in week 3, before the replay.
- Quota protection comes first because Features 5 and 6 will be tested with real phone reports, and a spent quota stops all extraction for the day.

## Phase 1: groundwork (do first)

| # | Task | From |
|---|---|---|
| 1.1 | **Q6:** one `report_effective_locations` definition, imported wherever it's needed (the merge engine's distance queries read this view) | review round 1 |
| 1.2 | **Q7:** keep the SQLAlchemy `Session` out of `app/domain/placement.py` | review round 1 |
| 1.3 | **D9:** below `EXTRACTION_MIN_CONFIDENCE` (default 0.4), place the report as unclassified. Tests: 0.1 is unclassified, 0.4 and up keep the type, the extraction row is stored unchanged | week-1 phone test |
| 1.4 | **Rejected key:** a Gemini 401/403 fails the job at once with a clear log line, instead of five retries | week-1 phone test |
| 1.5 | Migration **0006** `system_flags` and the pause state | F3 tasks 5, 15 |
| 1.6 | `PostgresQueue.defer` so a pause postpones jobs without spending attempts | F3 task 16 |
| 1.7 | Budget guard and the Gemini-only router (the Ollama branch waits for week 3) | F3 tasks 11, 12 |
| 1.8 | Re-record the Gemini fixtures from real `gemini-3.5-flash-lite` responses (needs the key; one-off, a few calls) | week-1 phone test |
| 1.9 | **Current extraction tie-break:** `ExtractionRepository.current_for_report` breaks ties on `id ASC`, the read repository on `id DESC`; use newest `created_at`, then `id` DESC everywhere (R13), with a test where two rows share a timestamp | Feature 6 planning |

**Phase 1 simplification:** the pause works in the backend this week (jobs are deferred, not failed), but the dispatcher's "extraction paused" banner arrives in week 3 with the stream, because it rides on the stream's queue stats (F4 tasks 18, 18b, 21).

## Phase 2: Feature 5, the merge engine

The full spec: `place` (candidate search by distance, time window, embedding similarity, same damage type, minus `merge_blocks`), merging two incidents, `split`, `undo` as a split of exactly what a merge brought in, cached-field recalculation, and the concurrency rules (locking order, R1). Plan: [merge-engine](merge-engine.md) (20 tasks, no migration).

**Week-2 scope notes:**
- `split` and `undo` are built and tested in the backend now; their buttons arrive with Feature 7 (incident page) in week 3.
- Low-confidence (D9) and failed extractions are never merge candidates by type.
- Thresholds start at the D7 defaults (150 m, 12 h, 0.75). Feature 9 tunes them.

## Phase 3: Feature 6, the ranking rules

Rule-based priority 0–100 with human-readable reasons, from `rules.yaml`, recalculated after every placement, merge, split and undo. It replaces the placeholder `NoopPriorityManager`, so incidents stop showing "Not ranked yet". Plan: [priority-rules](priority-rules.md) (14 core tasks plus 2 optional, no migration).

**Week-2 scope notes:**
- The list and pins already render priority bands and reasons (built in week 1 against the contract), so this phase is backend work plus checking the screen.
- `people_in_danger` adds no points (D7); it only shows the 911 notice.
- The `status_change` event kind already exists in migration 0003, so Feature 6 needs no migration.

## Checkpoint (end of week 2)

Manual, on a real phone through the tunnel, against `main`:
1. Send a photo of something that looks like storm damage from one spot.
2. A few minutes later, send a second photo of the same thing from a few metres away.
3. On `/dispatch`: one incident, "2 reports", a priority number with reasons, and the priority higher than after the first report.
4. Send a photo with no damage: it shows as unclassified and is not merged into the first incident.

## Moved to week 3

From the week-1 slice's W2 tier, built in week 3 **before** the storm replay:
- **Feature 4:** migration for the events index (was 0007; renumbered in build order), counts and the summary line, the live stream (17–23, 30, 31), held list updates (32, 33, 42, not cuttable), filters in the URL (34, 43), header badges, the menu, the announcer and the mobile layout (51–54, 57), and `seed_load` (59).
- **Feature 3:** Ollama fallback (10), the lease keeper and heartbeat (25, needed before anything slow runs), LangSmith tracing (29).
- **Feature 2:** the report status endpoint, `/intake/check` and confirmation polling (16, 22, 46).
- **Feature 7:** the incident page, including the split and undo buttons.

Week 3 also holds Feature 8 (work order), Feature 9 (evals and the storm replay) and Feature 10 (Kafka, the first cut). That is more than one week: when week 3 is planned, the order is replay-critical work first (stream, held updates, heartbeat, Feature 9), then Feature 7 and 8, with Kafka cut first.

## Migrations

Numbered in build order, so the chain never has gaps: **0006** is `system_flags` (phase 1). Feature 6's `status_change` migration, if it needs one, takes the next number; Feature 4's events index takes whatever is next when week 3 builds it. R12's fixed 0005–0007 numbering is superseded by this rule from 0006 on.

## Rough size

- Phase 1: about 5–7 hours (small, well-specified tasks plus one real-key fixture recording).
- Phase 2: about 10–12 hours (the plan's estimate). It is the largest and riskiest feature; the concurrency tests take time.
- Phase 3: about 5–6 hours for the core tasks (the plan's estimate).

Total **20–25 hours**, well over the 15-hour week now that both plans exist. If it runs long, drop 1.8 (fixtures) and Feature 6's edge cases that only the evals exercise, never the merge engine's concurrency tests.

## Found during the week-2 build and review (2026-12-24): week 3

- **An embedding quota that stays exhausted** defers one job every minute, each retry spending a generation call, until the daily budget is gone. Honour Gemini's retry delay, and fail the attempt after a few embedding deferrals of the same job.
- **Undo inserts its blocks in one statement.** Past about 21,800 pairs (Postgres's bind-parameter limit) it fails. Insert in chunks before Feature 7 adds the undo endpoint.
- **`DEFERRED` failed rows** record Gemini calls spent before a deferral, so the budget stays honest. Feature 9 must leave them out when it counts extraction failures.
- **Reports failed by a rejected key** stay failed after the key is fixed. Add a way to re-run them (a command, or a dispatcher action in Feature 7).
- **The pause is also set by the per-minute limit,** so the week-3 banner would flicker in a storm. Show the banner only for the daily budget, or debounce it.
- **The merge candidate cap (200)** applies before the type check. Hitting it is now logged; the storm replay should check that it never fires.

