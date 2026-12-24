# Week 3: measure it first

**Decided**: 2026-12-24 (option A: measurement first; contracts D12)
**Builds on**: [week-2](week-2.md) and the W2/W3 tiers of [week-1-slice](week-1-slice.md)
**Plans**: [live-map](live-map.md) and [extraction-worker](extraction-worker.md) for phase 1 · [evals-and-storm-simulator](evals-and-storm-simulator.md) for phases 2 and 3 (30 tasks)
**Contracts**: R1–R13 and D1–D12 bind.

## Goal

The README can state real numbers. By the end of the week:
- about 100 hand-labelled reports exist, with every extraction cached;
- `evals run` reports merge precision and recall, damage-type accuracy, urgent incidents in the top 10 and the median GPS location error, each with its numerator and denominator;
- a 500-report storm replayed through the real intake API, with a worker killed mid-run, loses **0** reports and creates **0** duplicates.

Like the earlier order files, this decides **order and scope only**. What each task does comes from its plan and the contracts.

## Why this order

- Four of the five targets are measured here; nothing else in the project produces them.
- The replay floods the list. Without the stream and held updates, the dispatcher screen jumps every 5 seconds during the demo, so they come first.
- A killed worker mid-replay is only survivable if leases are kept alive and expire cleanly, so the heartbeat comes before the replay.
- Evals can show that merging or ranking needs tuning. Doing them now leaves week 4 to fix that.

## Phase 1: ready for a flood (do first)

| # | Task | From |
|---|---|---|
| 1.1 | Heartbeat and lease keeper (`Queue.heartbeat`), so a slow job keeps its lease and a killed worker's lease expires | F3 task 25, F3 plan task 16 (second half) |
| 1.2 | Events index migration (next free number, D10) and the incident counts behind the summary line | F4 tasks 7, 11 |
| 1.3 | The live stream (server-sent events) and its client | F4 tasks 17–23, 30, 31 |
| 1.4 | Held list updates while the dispatcher reads ("4 updates — show"); not cuttable | F4 tasks 32, 33, 42 |
| 1.5 | Extraction-paused banner and header badges (queue counts); show the banner for the daily budget only, so a storm's per-minute limits don't make it flicker | F4 tasks 18, 18b, 21, 51, 52; week-2 review |
| 1.6 | Embedding quota that stays exhausted: honour Gemini's retry delay, fail the attempt after a few embedding deferrals of one job | week-2 review |

**Checkpoint:** with the stack running, `seed_load`-style traffic (or a quick script) adding a report a second keeps the list still behind the "updates" pill while the map updates live, and killing the worker loses nothing.

## Phase 2: the labelled dataset and the eval harness

The Feature 9 plan, tasks 1–19. It also builds two pieces week 3 had assumed were done: the simulator token (intake task 10) and the JSONL replay cache (extraction task 19).
- `evals/dataset/reports.jsonl`, the sheet importer and `evals validate` (coverage minimums, hard cases).
- **Labelling is yours: about 4 hours,** following the spec's guidance: about 40 true incidents, then 1–6 reports each, mostly your own photos.
- **Filling the extraction cache needs live Gemini calls,** about 2 per report plus repairs, so roughly 200–220 calls for 100 reports. That is the whole free daily budget, so plan on two days, or split the dataset in half. The budget guard pauses instead of failing, so a run that hits the limit resumes the next day.
- `evals run`: the metrics as defined in the spec, on the dev and test splits, with numerators and denominators. `DEFERRED` failed rows are not extraction failures.
- D11's experiment: the top-10 result with and without a single-report cap of 60.

## Phase 3: the storm replay

The Feature 9 spec, second half: `storm run --reports 500 --mode replay --chaos kill-worker`, through the real intake API with the simulator token, resubmits included. Checks: accepted = stored, 0 lost, 0 duplicates, 0 failed. Also confirm the merge candidate cap (200) is never logged during the run.

## Moved to week 4 (before hosting)

- **Feature 7:** incident page, split and undo buttons. Chunk undo's block inserts first (week-2 review).
- **Feature 8:** drafted work order, approve or reject.
- **The rest of Features 2–4:** filters in the URL, the menu, announcer and mobile layout, `seed_load`, the report status endpoint and confirmation polling.
- **Re-running reports failed by a rejected key** (a command, or a Feature 7 action).

Week 4 also holds Feature 11 (CI, hosting, README, demo video). If it runs short: Feature 8's editing before its approval, then Feature 7's split (undo stays).

## Cut (D12)

- **Feature 10, the Kafka adapter.**
- **Feature 12, voice notes,** and **Feature 13, landmark location** (the scope's first cuts).
- **The Ollama fallback** (F3 task 10) and **LangSmith tracing** (F3 task 29).

The queue interface, the `Extractor` interface and the model router keep the doors open for all of them.

## Rough size

- Phase 1: about 12–14 hours.
- Phase 2: about 15 hours of building (the plan's estimate), plus about 4 hours of your labelling and two days of Gemini quota.
- Phase 3: about 6 hours (the plan's estimate).

Total **33–35 hours** of building, plus the labelling: more than two 15-hour weeks of work, so expect phase 3 or the D11 experiment to slip into week 4. Over the 15-hour week again. If it runs long, cut in the plan's order: compose mode, the extra storm statistics, threshold tuning, `--orders`, then the D11 experiment. The 0-lost and 0-duplicate checks never do.

## Found during the phase-1 build and review (2026-12-24)

- **Phase 1 is built:** the heartbeat and lease keeper, the live stream (`GET /stream`, capped at `STREAM_MAX_SUBSCRIBERS`, ending when the session expires), held list updates, the queue badge, and the paused banner (daily budget only). Gemini's embedding retry delay is clamped between `RATE_WINDOW` and `EMBEDDING_MAX_RETRY_DELAY_S`.
- **A paid answer is lost on a non-rate-limit embedding failure** (a network error, say): only rate-limited embeddings save the model's answer for reuse, so the next attempt pays again. It costs quota, not correctness. Save `raw_output` there too if the recording runs short of quota.
- **One dispatcher can hold every stream slot.** Acceptable with one shared password; add a per-session cap if real accounts arrive.
- **Feature 9:** failed rows can carry `raw_output.saved_generation`; they are not successes. `DEFERRED: ` rows are deferrals; `EMBEDDING_FAILED: Gemini rate-limited the embedding again` rows are real failed attempts. `QUEUE_LEASE_S` is whole seconds, so the chaos run's shortest lease is 1 s.

## Phases 2 and 3 built (2026-12-24)

- **Phase 2 (Feature 9 tasks 1–19)** is on main: the dataset tools, `evals record`, `evals run`, `evals tune` and the baseline gate. What's left of phase 2 is the user's: label the sheet, prepare the photos, pass `make evals-validate`, then record over two days and run the evals (U2–U5).
- **Phase 3 (tasks 20–27)** is built: `make storm`, with the generator, checks, submitter, process control, runner and the chaos test (50 reports, a worker killed while holding a job, 3 repeats, 0 lost and 0 duplicates each time).
- **Decided:** the storm keeps the plan's per-incident report mix, so 500 reports make about 185 incidents, not 120 (the two numbers in the plan can't both hold).
- **A chaos run that never interrupts a job now fails.** On a much faster machine the chaos test could fail if worker 1 never holds a job within `STORM_CHAOS_WAIT_S`; raise that setting before loosening the check.
- **Left:** task 28, the real 500-report `make storm` on the labelled dataset, once the cache is recorded. Tasks 29–30 stay cut apart from the cheap stats the runner already writes.
