# Epic: disaster-damage-triage

**Created**: 2026-12-22
**Status**: in progress (all build work merged; Feature 9 waits on the labelled dataset, and hosting is deferred)
**Owner**: Nishi

---

## Why

After a storm, duplicate and vague damage reports hide what a public works crew should fix first. This prototype lets a resident submit a report from a phone and shows the dispatcher a ranked, deduplicated incident on a map, with a work order to approve. It costs $0 to build and demo, and gives measured results for a portfolio. The source document is `Disaster damage triage project scope.md`.

---

## Success Criteria

- [ ] The two-minute demo runs end to end: a photo becomes a pin; a second report of the same tree merges and its priority rises; the work order is approved; a simulated storm replays.
- [ ] Evals run in CI on about 100 hand-labeled reports. Targets: merge precision ≥ 90%, merge recall ≥ 80%, damage type accuracy ≥ 85%, 9 of 10 urgent incidents in the top 10, median GPS location error < 50 m.
- [ ] A 500-report storm replay loses 0 reports and creates 0 duplicate incidents.
- [ ] A hosted demo and a README with a demo video are live, at $0 with no billing turned on.

---

## Features

| # | Feature | Status | Spec | Plan | Depends On |
|---|---------|--------|------|------|------------|
| 1 | Foundation and data model | done | [spec](../specs/foundation-and-data-model.md) | [plan](../plans/foundation-and-data-model.md) | — |
| 2 | Report intake | done (D13 scope) | [spec](../specs/report-intake.md) | [plan](../plans/report-intake.md) | #1 |
| 3 | Extraction worker | done (D13 scope) | [spec](../specs/extraction-worker.md) | [plan](../plans/extraction-worker.md) | #2 |
| 4 | Live map and incident list | done (D13 scope) | [spec](../specs/live-map.md) | [plan](../plans/live-map.md) | #3 |
| 5 | Merge engine | done | [spec](../specs/merge-engine.md) | [plan](../plans/merge-engine.md) | #3 |
| 6 | Priority rules | done | [spec](../specs/priority-rules.md) | [plan](../plans/priority-rules.md) | #5 |
| 7 | Incident detail with undo and split | done | [spec](../specs/incident-detail.md) | [plan](../plans/incident-detail.md) | #4, #6 |
| 8 | Work order approval | done | [spec](../specs/work-order.md) | [plan](../plans/work-order.md) | #7 |
| 9 | Evals and storm simulator | built (numbers wait on the dataset) | [spec](../specs/evals-and-storm-simulator.md) | [plan](../plans/evals-and-storm-simulator.md) | #3, #5, #6 |
| 10 | Kafka adapter (optional) | cut (D12) | [spec](../specs/kafka-adapter.md) | — | #1, #9 |
| 11 | Ship: CI, hosting, README, demo | done: CI, README, demo script (hosting deferred, D14) | [spec](../specs/ship.md) | [plan](../plans/ship.md) | #8, #9 |
| 12 | Voice notes (should have) | cut (D12) | [spec](../specs/voice-notes.md) | — | #2, #3 |
| 13 | Landmark location (should have) | cut (D12) | [spec](../specs/landmark-location.md) | — | #3 |

Planned weeks: 1–4 in week 1, 5–7 in week 2, 8–10 in week 3, 11–13 in week 4.

---

## Feature Briefs

### Feature 1: Foundation and data model
Docker Compose with Postgres, PostGIS and pgvector, plus the Python backend and React frontend skeletons. Creates the decided schema: `reports` (never changed after insert), `incidents`, `incident_reports`, `incident_events` and `merge_blocks`. Also creates the queue interface with its Postgres implementation (`FOR UPDATE SKIP LOCKED`).

### Feature 2: Report intake
A phone-friendly report form with photo, text and a location button (geolocation needs HTTPS, so test through a Cloudflare Quick Tunnel). It ends on a confirmation screen. A FastAPI endpoint checks the input, stores the photo and the report, and adds it to the queue.

### Feature 3: Extraction worker
A LangGraph worker reads from the queue and pulls out the damage type (one of four), severity and hazard flags such as road blocked. It uses Gemini, with Ollama as the fallback, and stores an embedding. Processing a report twice is harmless, and every model output is cached so the storm replay never calls the API. Until #5 exists, each report creates its own incident.

### Feature 4: Live map and incident list
A MapLibre map on OpenFreeMap tiles shows incident pins with uncertainty circles, next to a ranked incident list and filters by type, status and priority. It updates live as reports are processed. Week-1 checkpoint: a phone photo shows up as a pin.

### Feature 5: Merge engine
Finds matching incidents for each new report using the same damage type, distance (PostGIS), a time window and embedding similarity (pgvector). It skips pairs in `merge_blocks`. Merges write `incident_events` rows with their evidence (distance, similarity, time gap). Thresholds will be tuned later against the eval set.

### Feature 6: Priority rules
A rule-based score built from the extracted fields and incident facts, such as a road blocked, a downed line, the number of reports and severity. Each score lists the reasons in plain language. It's recalculated whenever an incident changes, and the model never chooses the rank.

### Feature 7: Incident detail with undo and split
Shows an incident's merged reports, photos, transcript, why they were merged, and the reasons behind its priority. The dispatcher can split out selected reports or undo a merge (undo works as a split). Both write `merge_blocks` so the system doesn't re-merge them.

### Feature 8: Work order approval
Drafts a work order from an incident: location, type, hazards, suggested crew or equipment and the priority reasons. The dispatcher edits it, then approves or rejects it. Nothing counts as dispatched until it's approved.

### Feature 9: Evals and storm simulator
About 100 hand-labeled, made-up reports, each with its true incident ID, damage type and urgency. A pytest script measures merge precision and recall (over pairs of reports), damage type accuracy, urgent incidents in the top 10 and location error. The simulator replays 500 reports from cached outputs and checks for 0 lost reports and 0 duplicates.

### Feature 10: Kafka adapter (optional)
A Kafka implementation of the same queue interface, running in Docker. It's checked by running the storm replay through it, including killing the worker mid-replay. This is the first thing cut if week 3 slips.

### Feature 11: Ship: CI, hosting, README, demo
Runs the evals in GitHub Actions. Hosts a lighter demo on Render's free tier with Supabase, using the Postgres queue. Adds a README that reports only measured numbers, plus the two-minute demo video.

### Feature 12: Voice notes (should have)
Records or uploads a voice note in the report form, transcribes it locally with faster-whisper, and passes the transcript into extraction. If it's cut, demo step 3 uses a text report instead.

### Feature 13: Landmark location (should have)
Turns text like "near the school on Maple" into a point and an uncertainty radius using free map data. A landmark-location accuracy target should be added to #9 if this is built.

---

## Risks

- **Week 1 is the heaviest.** It covers setup, intake, extraction and the map with a lot of new tooling, so slippage would start here.
- **The Gemini free tier has low daily limits.** Cache every output and use Ollama as the fallback. Data sent on the free tier may be used to train Google's models, which is acceptable only because all reports are made up.
- **Merge quality depends on the labeled data.** The 100 reports need true incident IDs, which takes more labeling time than damage types alone.
- **Re-merging after an undo** is the most likely bug. `merge_blocks` exists to prevent it, so it needs explicit tests.
- **Free hosting sleeps.** Render sleeps after 15 idle minutes and Supabase pauses after a quiet week, so wake both before a live demo.
- **faster-whisper is slow without a GPU.**

---

## Notes

- Decided: pipeline code uses only the queue interface. The Postgres queue is used everywhere first, and Kafka is an optional second implementation.
- Decided: merge storage design (see CLAUDE.md).
- Cut order if time slips: #13, #12, #10.
- Landmark location moved from week 2 (in the scope doc) to week 4 because it's a should-have.
- Decided (2026-12-22): Features 2–4 are built as a thin end-to-end slice first. [plans/week-1-slice.md](../plans/week-1-slice.md) sets which plan tasks are built in week 1, week 2, later or only if time is left.
- Decided (2026-12-23): week 2 is merging and ranking first. [plans/week-2.md](../plans/week-2.md) has the order; the rest of Features 2–4, Feature 7 and the live stream move to week 3.
- Decided (2026-12-24): week 3 is measurement first. [plans/week-3.md](../plans/week-3.md) has the order; Features 7 and 8 move to week 4, and Features 10, 12 and 13 are cut (D12).
- Decided (2026-12-24): week 4 is Features 7, 8 and 11 (D13, [plans/week-4.md](../plans/week-4.md)). The rest of Features 2–4 is cut, so they are marked done at their current scope once week 4 merges.
- Decided (2026-12-24): the hosted demo is cut from week 4 (D14). Feature 11 builds CI, the README and the demo script now; hosting stays planned for later.
