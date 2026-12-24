# Spec: evals-and-storm-simulator

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 9)

---

## Problem

The project's value on a resume rests on measured numbers: merge precision and recall, damage type accuracy, ranking quality, location error, and zero lost reports under load. Without a labeled dataset, an exact definition for each metric and a repeatable run, those numbers would be guesses. Merge thresholds would be tuned by feel, and "no lost reports" would be a claim rather than a result. The free Gemini tier also rules out re-running the model on every evaluation.

## Goal

- One command, `uv run evals run --mode replay --split test`, measures every metric on about 100 hand-labeled, made-up reports. It makes **zero** model API calls and writes a dated, committed results file.
- `uv run storm run --reports 500 --mode replay --chaos kill-worker` replays a 500-report storm and finishes with **0 lost** reports, **0 duplicate** processing and **0 failed** jobs.
- The merge thresholds in settings come from a recorded grid search on the dev split, never from the test split.

## User Stories

- As the **developer**, I can change a prompt, the rules or a threshold and see within minutes whether the metrics improved or got worse, without spending API quota.
- As the **developer**, I can point to a committed results file for every number in the README and on my resume.
- As the **dispatcher** in the demo, I can watch hundreds of reports arrive over a few minutes and see them collapse into a ranked set of incidents.

## Requirements

### Must have

1. **Labeled dataset** in `evals/dataset/`:
   - `reports.jsonl`: one labeled report per line (see Data Model).
   - `photos/`: the photo files.
   - `LICENSES.md`: one row per photo giving its source and licence.
   - `dataset_version`: a content hash of the folder, calculated by a script.
2. **Dataset validator** (`uv run evals validate`) checks:
   - every line against the schema;
   - every referenced photo exists and has a row in `LICENSES.md`;
   - the true incidents are consistent (one true location and damage type per `true_incident_id`);
   - coverage minimums (see Labeling guidance).
3. **Extraction recording.**
   - `uv run evals record --model <m>` runs the live extractor once on every dataset item and storm-pool item.
   - It writes `evals/cache/extractions-<model>-<prompt_version>.jsonl`, keyed by a **content hash**: SHA-256 of the normalized text plus the photo bytes plus the audio bytes. Location is not part of the hash.
   - Each line is the full extraction output plus its embedding, `embedding_model` and `latency_ms`.
   - The file is committed to the repo.
   - Recording is the **only** step that calls a model API. It stops cleanly when the daily quota runs out and picks up where it left off on the next run.
4. **Replay extraction.** When `EXTRACTOR=replay`, Feature 3's `Extractor` interface uses a version that looks up the content hash in the cache file and writes a normal `report_extractions` row with the recorded model name, output and latency.
   - **A cache miss fails the job with `REPLAY_CACHE_MISS`.** It never falls back to a live API call.
5. **Eval harness** (`uv run evals run`):
   1. Creates a fresh, migrated eval database.
   2. Submits every report in the chosen split **through the real intake API**, in `submitted_offset_s` order.
   3. Runs a single worker in-process until the queue is empty after each submission, so the arrival order is deterministic.
   4. Calculates the metrics below and writes the results file.

   Options: `--split dev|test|all`, `--mode replay|live`, `--orders N`. The `--orders` option re-runs with N shuffled arrival orders and reports the mean, minimum and maximum, because merging depends on arrival order.
6. **Metrics:** exact definitions are in the Metrics section.
7. **Results file:**
   - Written to `evals/results/<YYYY-MM-DD>-<git_sha7>-<split>-<mode>.json`, plus a `.md` summary alongside it.
   - Contents: git SHA, `dataset_version`, split, model, `prompt_version`, merge thresholds, priority rules hash, every metric with its numerator and denominator, the confusion matrix, and the run time.
   - `evals/results/baseline.json` is a copy of the accepted results.
8. **pytest integration:** `tests/evals/`, marked `@pytest.mark.eval`.
   - It runs the harness in replay mode on the `test` split.
   - It fails if any metric drops more than **2 percentage points** below `baseline.json`, or if lost, duplicate or failed counts are above 0.
   - The targets are printed next to the results but are **not** enforced. They are goals, not gates.
9. **Storm simulator** (`uv run storm run`). Details are in the Storm simulator section.
10. **Threshold tuning** (`uv run evals tune`):
    - It searches every combination of `MERGE_MAX_DISTANCE_M` ∈ {50, 75, 100, 150, 200, 300}, `MERGE_MIN_SIMILARITY` ∈ {0.60, 0.65, …, 0.90} and `MERGE_TIME_WINDOW_H` ∈ {3, 6, 12, 24} on the **dev** split in replay mode.
    - It picks the combination with the **highest recall where precision ≥ 0.90**.
    - It writes `evals/results/<date>-tune.json` with the full grid.
    - The chosen values are copied into the settings defaults by hand. This command never runs on the test split.

### Nice to have
- `uv run evals report --readme` rewrites the results table in `README.md` between `<!-- results:start -->` and `<!-- results:end -->`, using `baseline.json`. Feature 11 uses this.
- B-cubed precision and recall alongside pairwise. They're less sensitive to large incidents.
- A per-hazard accuracy table (for example `road_blocked` and `live_wire`).
- `--live` comparison: record a second model, such as Ollama, into its own cache file and compare the two side by side.
- An HTML page showing the confusion matrix and the merge errors (pairs that were wrongly merged and pairs that should have merged).

### Out of scope
- Real resident data, or photos that can't be shared openly.
- Evaluating the work order text quality. It's judged by eye in the demo.
- Load testing beyond about 500 reports, or measuring performance on hosted infrastructure.
- Kafka-specific testing. Feature 10 re-runs this simulator with `QUEUE_BACKEND=kafka`.
- Evaluating the time window. See Edge Case 9.

---

## Data Model

No new database tables. The harness uses the Feature 1 tables in a separate eval database (`EVAL_DATABASE_URL`). All dataset and cache files live in the repo.

### `evals/dataset/reports.jsonl`: one line per report
| Field | Type | Notes |
|---|---|---|
| eval_id | string | Stable, for example `r001`. |
| split | `dev` \| `test` | About 60 dev and 40 test. **Split by true incident**, so all reports of one incident land in the same split. |
| text | string \| null | |
| photo | string \| null | Path relative to `photos/`. |
| audio | string \| null | Path to a voice note. Only used if Feature 12 is built. |
| lat, lon | number \| null | **Where the resident stood**, not where the damage is. |
| accuracy_m | number \| null | GPS accuracy as the phone would report it. |
| location_source | `gps` \| `exif` \| `manual` \| `landmark` \| `none` | |
| landmark_text | string \| null | For example "near the school on Maple". |
| submitted_offset_s | integer | Seconds after the start of the storm. Sets the arrival order. |
| label.true_incident_id | string | For example `inc-017`. Every report has one, including single reports. |
| label.damage_type | DamageType | |
| label.severity | Severity | |
| label.hazards | object | Same keys as the extraction contract. Optional per key. |
| label.urgent | boolean | Set **per true incident** (the validator checks it's consistent): "a crew should go to this first". |
| label.true_lat, label.true_lon | number | Where the damage actually is, set **per true incident**. |
| label.notes | string \| null | Why a hard case is hard. |

### `evals/dataset/LICENSES.md`
One row per photo: file, source URL or "own photo", author, licence, attribution text.

**Allowed licences:** your own photos, CC0, public domain, CC BY and CC BY-SA. **Not allowed:** NC, ND, "all rights reserved", AI-generated images of real places, and photos showing identifiable faces or readable licence plates.

### `evals/cache/extractions-<model>-<prompt_version>.jsonl`
`{ "content_hash", "model", "prompt_version", "output": <extraction contract object>, "embedding": [768 floats], "embedding_model", "latency_ms", "recorded_at" }`

### `evals/storm/pool.jsonl`
About 100 extra unlabeled items with text and photos, used only by the simulator, with their extractions recorded in the same cache files. Each item carries `pool_incident_hint` so the generator can group reports realistically.

---

## Labeling guidance (about 100 reports in about 4 hours)

1. **Start with incidents, not reports.** Write about 40 true incidents first, each with a damage type, severity, urgency, true location in `TOWN_BBOX` and a short description. Put them in a sheet.
2. **Then write 1–6 reports per incident.** Vary the wording ("tree down", "big oak blocking Maple"), the photo, how much detail is given, and where the resident is standing (5–80 m from the damage, with realistic `accuracy_m` from 5 to 50 m).
3. **A language model can draft the report wording, but you set every label by hand.**
4. **Coverage minimums**, which the validator checks:
   - At least 20 reports of each damage type.
   - At least 12 urgent incidents, so "urgent in top 10" can be measured.
   - At least 15 single-report incidents.
   - At least 10 incidents with 3 or more reports.
   - At least 10 reports with text only and at least 10 with a photo only.
5. **Include deliberate hard cases**, flagged with `label.notes`:
   - Two different fallen trees 60–120 m apart on the same street (must not merge).
   - One flooded underpass reported from both sides (must merge).
   - A downed line that a resident calls "a fallen tree" (a cross-type duplicate).
   - Vague text with no photo.
   - A report with no location but a landmark description.
6. **Convert and check.** A script (`uv run evals import-sheet <csv>`) turns the sheet into `reports.jsonl`, then `evals validate` checks it.

---

## Metrics: exact definitions

Each metric is calculated on the final state after the whole split has been submitted and the queue is empty. A report's **predicted incident** is its active `incident_reports` row, following `merged_into_id` to the surviving incident.

| Metric | Definition | Target |
|---|---|---|
| **Merge precision (pairwise)** | Over all unordered pairs of reports in the split: TP = same predicted incident **and** same `true_incident_id`; FP = same predicted incident but different true incidents. Precision = TP / (TP + FP). | ≥ 0.90 |
| **Merge recall (pairwise)** | FN = same true incident but different predicted incidents. Recall = TP / (TP + FN). | ≥ 0.80 |
| **Damage type accuracy** | Per report: the current extraction's `damage_type` equals `label.damage_type`. A failed or missing extraction counts as wrong. Accuracy = correct / all reports. Also outputs a 4×5 confusion matrix (the extra column is "no extraction") and macro-F1. | ≥ 0.85 |
| **Urgent in the top 10** | Rank the open incidents by `priority` descending, breaking ties by the oldest `created_at`, then by `id`. Map each predicted incident to the true incident that most of its reports belong to (if tied, the earliest report's). A predicted incident counts as urgent if its true incident is urgent **and** it is the first predicted incident in the top 10 to map to that true incident. Duplicates of the same urgent incident waste a slot, which penalizes merges that were missed. Score = urgent count in the top 10, out of 10. | 9 of 10 |
| **Median location error (GPS)** | For every predicted incident containing at least one report with `location_source = gps`: the distance in metres (PostGIS `ST_Distance` on geography) from the incident `centroid` to the mapped true incident's (`true_lat`, `true_lon`). Reports the median and the 90th percentile. | < 50 m |
| **Landmark location error** *(only if Feature 13 is built)* | For each report with `location_source = landmark`: the distance from its resolved point to the true location. Reports the median, plus the **coverage**: the share of reports whose true location falls inside the reported uncertainty radius. | Set when Feature 13 is specified. |
| **Extraction failures** | The number of reports with no succeeded extraction. | Reported. |

Every metric is stored with its numerator and denominator, so it can be re-checked.

---

## Storm simulator

`uv run storm run --reports 500 --duration 10m --mode replay [--seed 42] [--speed 1.0] [--concurrency 3] [--chaos kill-worker --chaos-at 0.4 --chaos-down 10s] [--resubmit-rate 0.05]`

**Generating the storm:**
1. Using a fixed seed, create about 120 storm incidents inside `TOWN_BBOX`, weighted toward a few streets.
2. Give each incident 1–10 reports, drawn so most have 1–3 reports and a few have many.
3. Take each report's content from the dataset plus `storm/pool.jsonl`, matching the damage type. Content is reused so every report is a cache hit. The resident's standing position gets random noise of 5–80 m around the incident.
4. **Arrival times** follow an uneven random (Poisson) pattern over `--duration`: a steady rise, a peak at about 40% of the run, and a long tail. `--speed` compresses or stretches it.

**Running the storm:**
- Reports are submitted to the **real intake API over HTTP**, with `client_submission_id = sim:<run_id>:<n>` and `source = simulator`.
- **`--resubmit-rate`** sends that share of reports a second time with the same `client_submission_id`, to test that intake ignores repeats.
- **`--chaos kill-worker`:** when the given share of reports has been submitted, the simulator sends SIGKILL to the worker process (`docker compose kill worker`, or the subprocess it started). It restarts the worker after `--chaos-down`. Any job the worker held must be picked up again once its lease expires.

**After the run,** the simulator waits for the queue to empty, then queries the database. Every check is filtered to `client_submission_id LIKE 'sim:<run_id>:%'`:

| Check | Pass condition |
|---|---|
| Accepted = stored | The number of unique accepted `client_submission_id` values equals the number of `reports` rows. Resubmits must not create rows. |
| 0 lost | Every report has exactly one `queue_jobs` row (by `dedupe_key`) with `status = done` **and** exactly one active `incident_reports` row. |
| 0 duplicates | No `dedupe_key` has more than one job; no report has more than one active `incident_reports` row; no report has more than one `incident_events` row of kind `create` or `merge` adding it. |
| 0 failed | No job has `status = failed`. Any `REPLAY_CACHE_MISS` is listed by content hash. |

**Also reported:** reports per minute, the time from submission to the report appearing in an incident (median and 95th percentile), and the maximum queue depth. Because the generator knows each report's true storm incident, merge precision and recall are also calculated for the storm, clearly labelled "storm (synthetic)".

**Output:** `evals/results/<date>-<sha7>-storm-<mode>.json`. The process exits non-zero if any check fails.

**Demo use:** `--speed` lets the two-minute demo show a few hundred reports arriving in about 60 seconds.

---

## API Changes

None of its own. The simulator and harness use Feature 2's intake API. Two things are needed from other features:
- **Feature 2:** a way past the per-IP rate limit for simulated traffic. Proposed: a `SIMULATOR_TOKEN` setting. A request carrying the header `X-Simulator-Token` with that value is exempt from the rate limit and allowed to set `source = simulator`. If the setting is unset, the header is ignored.
- **Feature 3:** an `Extractor` interface with live and replay versions, chosen by the `EXTRACTOR` setting (`live` | `replay`).

## UI Changes

None. Storm results show up in the existing dispatcher map and list through the live updates stream.

---

## Edge Cases

1. **Replay cache miss** (for example, a changed prompt or an edited photo). The job fails with `REPLAY_CACHE_MISS` and is listed by content hash. The run fails and tells you to re-run `evals record`. It never quietly calls the API.
2. **The quota runs out partway through recording.** Items already recorded are kept, and the next run skips cached hashes and continues.
3. **A predicted incident mixes reports from two true incidents.** It maps to the true incident most of its reports belong to (if tied, the earliest report's). The pairwise metrics still count every wrong pair.
4. **One urgent true incident is split across several predicted incidents.** Only the first one counts toward urgent-in-top-10.
5. **Priority ties.** These are broken by the oldest `created_at`, then by `id`, so the score is the same on every run.
6. **A report's extraction failed.** It counts as wrong for damage type accuracy. For merging, it stays in whatever incident Feature 5 puts it in (probably on its own) and is scored normally.
7. **The worker is killed in the middle of a transaction.** Postgres rolls the transaction back. The job's lease expires and it is picked up again. Processing the report again must be harmless.
8. **A resubmitted report arrives while the first copy is still being processed.** Intake recognizes the same `client_submission_id` and returns the original report.
9. **The merge time window can't be tested.** Reports get `created_at = now()` when stored, so evals and compressed storms all fall inside any time window. Evals don't measure time-window behaviour, and the dataset doesn't depend on it. This is noted in the results file.
10. **Fewer than 10 open incidents, or fewer than 10 urgent ones.** The validator refuses a dataset with fewer than 12 urgent incidents. At run time the score is "k of min(10, open incidents)", and a warning is shown.
11. **Results depend on arrival order.** `--orders N` reports the spread. Resume numbers use the fixed order (`submitted_offset_s`) on the test split.
12. **A photo has a licence problem.** The validator fails if any photo has no row in `LICENSES.md`.

---

## Testing Criteria

### Happy path
- `evals validate` passes on the committed dataset.
- `evals run --mode replay --split test` finishes with no network access (blocked in the test) and writes a results file that matches the schema.
- Each metric function, given a small hand-built example of predicted and true groupings, returns the hand-calculated precision, recall, accuracy, urgent-in-top-10 and median.
- `storm run --reports 50 --mode replay` passes all four checks.
- `evals tune` on a tiny grid writes a tune file and picks the combination with the highest recall where precision ≥ 0.90.

### Edge cases
- A cache miss fails the job with `REPLAY_CACHE_MISS`, and no HTTP request reaches the model provider (checked with a mocked client).
- Storm with `--chaos kill-worker` and `--resubmit-rate 0.1`: 0 lost, 0 duplicates and 0 failed.
- Urgent-in-top-10 with one true incident split into two predicted incidents: the second one doesn't count.
- Ties in priority: the same order on 5 repeated runs.
- A dataset with an inconsistent `true_incident_id` (two different true locations) is rejected by the validator.
- The baseline check fails when a metric is pushed down 3 points.

---

## Dependencies

- **Feature 1:** schema and queue (`queue_jobs`, `incident_reports`, `incident_events`).
- **Feature 2:** intake API, `client_submission_id` handling, and the `SIMULATOR_TOKEN` exemption.
- **Feature 3:** the `Extractor` interface with live and replay versions; the content-hash function shared with this feature.
- **Feature 5:** merging and the settings for its thresholds.
- **Feature 6:** priority, with a deterministic tie-break.
- **Feature 13** (optional): needed for landmark-location error.
- Used by Feature 10 (Kafka proof) and Feature 11 (CI and README).

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (zero API calls in replay; 0 lost, duplicate and failed; dated results file)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] Data model defined (no new tables; file formats given)
- [x] Column and field types correct
- [x] Soft delete: not applicable (separate eval database, recreated each run)
- [x] No new endpoints. Requests to Features 2 and 3 are listed in snake_case.
- [x] 12 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed

---

## Decisions made without asking

- **Dataset format:** JSONL plus a photo folder plus `LICENSES.md`. *Alternative:* a CSV, or label tables in the database. JSONL handles nested labels and is easy to compare between versions.
- **Dev/test split by true incident (about 60/40).** *Alternative:* no split. Thresholds tuned on the same data they're measured on would make the resume numbers look better than they are.
- **The replay cache is keyed by a content hash, in a committed file.** *Alternative:* reading `report_extractions` rows left by earlier runs. CI and fresh databases have no earlier rows, and new report IDs are created on every run.
- **A cache miss fails the job, with no live fallback.** *Alternative:* quietly call the API. The whole point is to guarantee zero quota use and repeatable numbers.
- **Pairwise precision and recall are the headline merge metrics.** *Alternative:* B-cubed. Pairwise is what the scope's targets imply; B-cubed is a nice-to-have.
- **Urgent-in-top-10 counts duplicate predicted incidents only once.** *Alternative:* count every predicted incident mapped to an urgent one. That would reward missed merges.
- **Location error is measured from the incident centroid to the true damage location.** *Alternative:* from the report's own point. The dispatcher sees the incident, not the individual report.
- **CI fails on a drop of more than 2 points against the baseline, not on missing the targets.** *Alternative:* enforce the targets. They're goals, and enforcing them would block every commit until the project is finished.
- **Threshold selection: the highest recall where precision ≥ 0.90.** *Alternative:* the best F1. The scope puts precision first, because a wrong merge hides a real incident.
- **The storm reuses recorded content with fresh noise on location.** *Alternative:* generating new text per report. New text would miss the cache and need API calls.
- **The storm submits over real HTTP.** *Alternative:* inserting directly into the database. Going through the intake API tests the "accepted = stored" path, including resubmits.
- **The eval harness runs a single worker in-process.** *Alternative:* concurrent workers. Merge results depend on order, so the eval must be deterministic. Concurrency is tested by the storm instead.

## Open questions for the user

1. Is about 4 hours of labeling acceptable, or should the eval set shrink to about 70 reports, leaving the merge metrics on a smaller set of pairs?
2. Will you take most photos yourself (simplest licensing) or collect CC-licensed ones (more variety, more paperwork)?
3. **Contract requests (not changes):** `SIMULATOR_TOKEN` for Feature 2, and the `Extractor` live/replay interface for Feature 3. Please confirm.

---

## Reconciliation (2026-12-22)

See `_shared-contracts.md` → *Cross-spec resolutions*. Where this spec says otherwise, these win:

- **R3:** the simulator and eval runs send `simulated_received_at`, so the merge time window **is** tested. Edge case 9 and the out-of-scope item about the time window no longer apply. Add a time-window case to the dataset.
- **R5:** the setting is `EXTRACTION_MODE=replay`; `EXTRACTOR` isn't used. The JSONL cache is the second step of Feature 3's lookup.
- **R6:** `SIMULATOR_TOKEN` is accepted by Feature 2 and also allows the `source` and `simulated_received_at` fields.

---

## Open questions resolved (2026-12-22)

The user accepted the defaults. See `_shared-contracts.md` → *User decisions*.

- D2: about 100 reports, mostly the user's own photos.
- D5: a hosted 'Replay storm' button (dispatcher only, cached extractions only).
- D1: the town name is still to be supplied.

## From the live-map Design Gate (2026-12-22)

The `/dispatch` screen reserves the slot for the replay (see `.planning/design/screens/live-map.md`, Screen R). This feature owns the endpoints behind it:
- **Start and cancel:** the user menu item "Demo: replay storm…" opens a confirm dialog, and a header chip shows "Demo replay 120 / 500" with Cancel. This feature supplies the start, cancel and progress endpoints (progress can ride on `queue.stats` or its own SSE event).
- **Measured results only:** the finished state shows counts from the server ("500 sent, 498 processed, 2 failed"), never a fixed claim.
- **Reset demo data:** because the replay adds reports to a shared hosted database, add a dispatcher-only "Reset demo data" action (in the same menu, with a confirm) that soft-deletes simulator-sourced reports and the incidents made only of them (reports are never edited or hard-deleted, per the merge design). It never touches `source = resident` reports.

## Added from the week-2 review (2026-12-24)

- **Single-report cap (D11).** Measure the top-10 urgent target with and without a cap on what a single-report incident can score (start with 60). Keep the cap only if it doesn't lower the top-10 result; record both numbers.
