# Plan: evals-and-storm-simulator

**Spec**: .planning/specs/evals-and-storm-simulator.md
**Epic**: disaster-damage-triage (Feature 9)
**Order file**: [week-3](week-3.md), phases 2 and 3 (D12)
**Created**: 2026-12-24
**Status**: draft
**Mode**: backend and command-line tools only (no UI; the hosted "Replay storm" button is deferred, see the end)

> **Reconciled by the lead (2026-12-24).** Where this note and the text below differ, this note wins (contracts R14):
> - **Q1 urgent in the top 10:** keep k / min(10, urgent incidents, open incidents) on each split with "≥ 5 urgent per split" in the validator, and report the `all` result beside it. The ranking rules aren't fitted to dev, so `all` is a fair headline for that one metric; merge numbers come from the test split only.
> - **Q2 duplicates:** count placement events per report by `evidence.report_id`, as planned. The spec's wording changes to match (R14).
> - **Q3:** `REPLAY_CACHE_MISS` ends the job at once (a miss can't succeed on a retry). Task 5 may edit Feature 3's `JOB_ENDING_ERROR_CODES`.
> - **Q4:** the storm pool is cut; the storm reuses dataset content, so every report is a cache hit.
> - **Q5:** commands are `uv run python -m app.evals …` / `… app.storm …` plus `make` targets. `package` stays false.
> - **Q6:** the hosted "Replay storm" button and "Reset demo data" belong to Feature 11 in week 4, reusing `app/storm/generate.py`.
> - **Q7:** if the D11 cap helps on dev, Feature 6 adopts it in week 4 (a `single_report_cap` rules key plus scoring tests). This plan only measures it.
> - **Q8: yes.** The dataset allows `label.damage_type: null` for 3–5 "no damage" reports (like the deer photo). Such a report counts as correct only if it ends up unclassified, and they let Feature 9 check `EXTRACTION_MIN_CONFIDENCE`. They are excluded from the coverage minimums per type.
> - **Q9:** the intake passcode stays with Feature 11.

The spec and `_shared-contracts.md` bind. Where they differ, these win:
- **R3:** every run sends `simulated_received_at`, so the merge time window **is** tested. Spec edge case 9 no longer applies.
- **R5:** the setting is `EXTRACTION_MODE=replay`. The cache key is (`content_hash`, `PROMPT_VERSION`, embedding model). Lookups go to the database first, then the JSONL files. A miss fails the job with `REPLAY_CACHE_MISS`. Only the recording command writes the JSONL files.
- **R6:** with a valid `X-Simulator-Token`, intake skips the rate limit and accepts `source` and `simulated_received_at`.
- **R12:** `app/domain/content_hash.py` is the only hash. The loaders hash the dataset photo **file bytes**, which are exactly what they upload.
- **R13:** the current extraction is the newest `created_at`, then `id` DESC.
- **D9:** confidence below `EXTRACTION_MIN_CONFIDENCE` means the report is placed as unclassified. This plan reports how many fall below.
- **D11:** the top-10 result is measured with and without a single-report cap of 60.
- **The ranking order:** `app/priority/ranking.py`, with priority descending (NULL last), then the oldest active `received_at`, then `id`. The spec's "oldest `created_at`" is superseded by R3.

The spec's own *Reconciliation*, *Open questions resolved* and *Added from the week-2 review* sections also win over its earlier text. So do the findings from the week-2 build:
- `DEFERRED` failed rows are not extraction failures.
- The merge candidate cap (200) must never fire during an eval or a storm.

## What already exists, and what this plan has to build first

| Need | State on `main` | In this plan |
|---|---|---|
| `SIMULATOR_TOKEN` setting, the `source`/`simulated_received_at`/`sim:` ID handling in `ReportForm` and `IntakeManager` | built | used as is |
| `get_intake_access` (the token check) | **a stub**: every request is a resident (`app/api/intake_access.py`, intake task 10) | task 3 builds the simulator half. The passcode half stays with Feature 11 |
| JSONL replay cache (`ReplayCache`, extraction plan task 19, and the JSONL half of task 23) | **not built**: `check_cache` has a placeholder comment | tasks 4 and 5 |
| Heartbeat and lease keeper (`Queue.heartbeat`) | not built (week-3 task 1.1) | **dependency**: needed before the chaos storm (task 27) |
| `rank()` and `urgent_in_top_k()` | built (`app/priority/ranking.py`) | used by the metrics |
| `PriorityRepository.rank_keys` | built | used by the eval repository |
| `create_database`, `drop_database`, `truncate_all`, `alembic_config` | in `tests/conftest.py` only | task 2 moves them into `app/db/maintenance.py`, and conftest imports them |
| `[tool.uv] package = false` | so `[project.scripts]` are never installed | the commands are `uv run python -m app.evals …` and `uv run python -m app.storm …`, plus `make` targets (see Decisions) |

---

## Architecture

### Where things live

The **data** lives at the repo root, beside the code that reads it. Compose already plans `./evals:/evals:ro` (extraction plan task 31), and `REPLAY_CACHE_DIR` defaults to `../evals/cache` from `backend/`.

```
evals/
  dataset/
    README.md                 labelling guide + column reference (task 7)
    reports.jsonl             generated by import-sheet, committed
    LICENSES.md               generated by import-sheet from photos.csv, committed
    dataset_version           generated by `evals version`, committed
    photos/*.jpg              prepared copies only (no EXIF, ≤ 1280 px, ≤ 500 KB), committed
    sheet/                    the user's three CSV exports (incidents, reports, photos), committed
  cache/
    extractions-<model>-<prompt_version>.jsonl   recorded successes, committed
    failures-<model>-<prompt_version>.jsonl      recorded permanent failures, committed
  results/
    <YYYY-MM-DD>-<sha7>-<split>-replay.json/.md  committed
    <YYYY-MM-DD>-tune.json                       committed
    <YYYY-MM-DD>-<sha7>-storm-replay.json        committed
    baseline.json                                committed copy of the accepted run
  runs/                       gitignored: worker and api logs, temp media from storm runs
```

The **code** lives in `backend/app/`. It needs `app` imports, and the storm generator must ship in the image for Feature 11's hosted replay button.

| Component | Location | Kind | Notes |
|---|---|---|---|
| Eval settings | `app/config.py` | changed | `eval_database_url` (`…/triage_eval`), `storm_database_url` (`…/triage_storm_eval`), `record_database_url` (`…/triage_record_eval`), `replay_cache_dir` (`../evals/cache`), `replay_model` (defaults to `gemini_model`), `evals_dir` (`../evals`) |
| Database maintenance | `app/db/maintenance.py` | new | `create_database`, `drop_database`, `migrate_head`, `truncate_all`, `alembic_config`, `check_eval_database_url` (the name ends in `_eval` and differs from both `DATABASE_URL`'s and `TEST_DATABASE_URL`'s database) |
| Simulator access | `app/api/intake_access.py` | changed | the real `get_intake_access(settings, header)` |
| Replay cache | `app/extraction/replay_cache.py` | new | `CacheLine` (the one line model; the recorder writes it), `ReplayCache.load(...)`, `lookup(content_hash)` |
| Replay JSONL hit | `app/managers/extraction_manager.py`, `app/worker/wiring.py` | changed | `check_cache` consults `ReplayCache` after the database in replay mode. A miss ends the job |
| Dataset model | `app/evals/dataset.py` | new, pure | `DatasetReport`, `Label`, `load_reports(path)`, `dataset_version(dir)` |
| Sheet importer | `app/evals/sheet.py` | new, pure plus file I/O | `write_template(dir)`, `import_sheet(dir) -> (reports, licences)` |
| Photo preparation | `app/evals/photos.py` | new | `prepare(src, dest)` with Pillow: orient, strip metadata, resize, re-encode |
| Validator | `app/evals/validate.py` | new, pure plus file reads | `validate(dataset_dir, *, cache=None) -> list[Problem]` |
| Metrics | `app/evals/metrics.py` | new, pure | pairwise P/R, accuracy and confusion, macro-F1, urgent-in-top-k, location error, confidence table, `apply_single_report_cap` |
| Final-state reads | `app/repositories/eval_repository.py` | new | per-report predicted incident and current extraction, incident rank keys and centroid distances, job counts |
| Harness | `app/evals/harness.py` | new (composition root) | in-process intake (`TestClient` over `create_app`, no socket) plus `build_worker`, one report at a time |
| Results | `app/evals/results.py` | new, pure plus file writes | `EvalResults` model, file naming, the `.md` summary, `compare(baseline, current)` |
| Recorder | `app/evals/record.py` | new (composition root) | fills the cache through the real live pipeline in `triage_record_eval`, resumable |
| Run and tune | `app/evals/run.py`, `app/evals/tune.py` | new | `run` = fresh database + harness + metrics + D11 + results; `tune` = grid on dev |
| Evals CLI | `app/evals/__main__.py` | new | `import-sheet`, `prepare-photos`, `validate`, `version`, `record`, `run`, `tune` |
| Storm generator | `app/storm/generate.py` | new, pure | seeded incidents, reports, arrivals, resubmits, ground truth |
| Storm checks SQL | `app/repositories/storm_repository.py` | new | the four checks, cache misses, latency, queue depth |
| Storm checks | `app/storm/checks.py` | new, pure | pass/fail per check, cap-log scan, exit code |
| Storm processes | `app/storm/processes.py` | new | start the api and worker as subprocesses on the storm database, SIGKILL and restart |
| Storm submitter | `app/storm/submit.py` | new | scheduled HTTP submissions with resubmits, accepted-ID tally |
| Storm runner and CLI | `app/storm/runner.py`, `app/storm/__main__.py` | new | orchestration, the results file, the exit code |

**Layering.** The pure modules (`dataset`, `sheet` parsing, `metrics`, `validate` rules, `results`, `storm/generate`, `storm/checks`) import no database code; task 19 adds a guard to `tests/test_layer_imports.py`. All SQL is in the two new repositories. `harness`, `record`, `run`, `tune`, `storm/runner` and the two `__main__` modules are composition roots, like `app/worker/wiring.py`, so they may build sessions. They reach the system **only** through the intake API, `build_worker`, and the repositories. The harness never inserts reports or extractions directly.

### Files changed outside the new modules

| File | Change |
|---|---|
| `app/config.py` | the six settings above |
| `app/api/intake_access.py` | the real simulator-token check |
| `app/managers/extraction_manager.py` | the JSONL hit path; `REPLAY_CACHE_MISS` joins `JOB_ENDING_ERROR_CODES` (see Decisions) |
| `app/worker/wiring.py` | loads `ReplayCache` at startup in replay mode |
| `tests/conftest.py` | imports the maintenance helpers instead of defining them (behaviour unchanged) |
| `tests/test_layer_imports.py` | the purity guard for the eval and storm modules |
| `backend/pyproject.toml` | the `eval` and `storm` markers; `addopts` adds `-m "not eval and not storm"` |
| `Makefile` | `evals-validate`, `evals-record`, `evals-run`, `evals-tune`, `storm`, `test-evals` |
| `.gitignore`, `.env.example`, `CLAUDE.md` | `evals/runs/`; the new settings; command rows and a layout line |

No migration. No new tables.

---

## How a run gets a clean database (decided)

Every eval and storm run uses a **dedicated database on the same compose Postgres server** (port 5435). The test database stays out of it.

| Database | Used by | Life |
|---|---|---|
| `triage_eval` | `evals run`, `evals tune` | dropped, re-created and migrated to head at the start of every `run`. `tune` migrates once, then truncates between grid points |
| `triage_storm_eval` | `storm run` | dropped, re-created and migrated at the start of every storm |
| `triage_record_eval` | `evals record` | **persistent**: its `report_extractions.gemini_calls` are the budget guard's ledger across a day, and its pending jobs are how a paused recording resumes |

`check_eval_database_url` refuses to start unless the database name ends in `_eval` and differs from both `DATABASE_URL`'s and `TEST_DATABASE_URL`'s database. The test guard's `_test` rule means the two can never collide. Inside pytest, the harness and runner take an engine or URL directly, so tests use the truncated `triage_test` database or a `scratch_database_url`, and the guard is tested on its own.

**Why this design:**
- A dropped-and-migrated database guarantees that no dev rows, seed data or leftover incidents change a merge. It also tests the migrations on every run, and it is exactly what CI (Feature 11) does with a fresh Postgres service.
- It costs about 3–5 s a run. **Alternatives:**
  - truncating the dev database (forbidden);
  - a schema per run (PostGIS and pgvector live in `public`, and the migrations assume it);
  - Testcontainers (an extra dependency, and Docker inside CI);
  - filtering the dev database by `client_submission_id` (other reports would still be merge candidates, so the numbers would change).

---

## The dataset: format, photos, licences

### `reports.jsonl` (generated; the spec's Data Model, with these settled)
- Every field in the spec's table. `label.*` is **denormalised**: copied from the incident onto each report, so one line stands alone. The validator checks the copies agree.
- `label.hard_case` (new, optional): one of the tags `near_but_separate`, `both_sides`, `cross_type`, `vague_no_photo`, `landmark_only` or `time_window`. The validator requires at least one true incident with each tag.
- `location_source` is how the loader submits:

  | Value | Submitted as |
  |---|---|
  | `gps` | `latitude`, `longitude`, `accuracy_m` |
  | `manual` | a pin |
  | `exif` | `location_source=none` plus `exif_latitude`, `exif_longitude` and `exif_taken_at` = the simulated received time. The photo files never carry EXIF |
  | `landmark` | `none` (Feature 13 is cut); `landmark_text` is kept for later |
  | `none` | no location |
- `audio` stays `null` (Feature 12 is cut). The validator rejects a non-null value.

### Photos
- **Only prepared copies are committed:** `evals prepare-photos <originals_dir>`, task 8. Originals stay outside the repo. Preparing a photo:
  - applies the EXIF orientation;
  - **strips every metadata block, including GPS**. Many of these are the user's own photos, taken around their home town, so their location must never be published;
  - resizes the long side to ≤ 1280 px;
  - re-encodes as JPEG at quality 80, lowering the quality in steps until the file is ≤ 500 KB.
- **The limits, which the validator enforces:** JPEG only; filenames `[a-z0-9-]+\.jpg`; each file ≤ 500 KB; the folder ≤ 40 MB; no EXIF block. About 100 photos at about 250 KB is about 25 MB, small enough that Git LFS isn't needed.
- **The content hash is taken over these committed bytes,** which are exactly what the loaders upload (R5: "as the server received them"). Re-preparing or editing a photo changes its hash, and `evals validate --cache` then lists it as uncached.

### `LICENSES.md` (generated; never edited by hand)
- `import-sheet` writes it from `photos.csv`, with a header line saying so. It is a Markdown table: `file | source | author | licence | attribution | no faces or plates`.
- **Allowed `licence` values:** `own`, `CC0-1.0`, `PD`, `CC-BY-2.0`, `CC-BY-3.0`, `CC-BY-4.0`, `CC-BY-SA-2.0`, `CC-BY-SA-3.0`, `CC-BY-SA-4.0`. Anything containing `NC` or `ND`, and any other value, is rejected.
- `source` is `own photo` or an `https://` URL; non-`own` licences need an author and an attribution.
- `no faces or plates` must be `yes`. That is the user's own check: the validator can't see faces.
- **Validator rules:** every photo referenced by a report has exactly one row, every row's file exists, and no photo is unreferenced. Unreferenced is a warning, not a failure.

### `dataset_version`
SHA-256 over the sorted list of (relative path, SHA-256 of the file) for `reports.jsonl`, `LICENSES.md` and `photos/*`. `evals version` writes it. `evals validate` fails when it is stale, so every results file names the exact data it measured.

---

## The user's work (outside the code tasks)

About 4 hours of labelling, plus photos, plus two short recording sessions on two days. **Nothing here is done by a builder agent.** Every report is made up; no real resident data.

| # | What the user produces | When | Needs |
|---|---|---|---|
| U1 | **Photos:** about 60–80 of their own (fallen branches, puddles or ponding, potholes and cracked roads, leaning poles and hanging lines, all taken from public places), plus openly licensed ones to fill gaps (usually flooding and downed lines; for example Wikimedia Commons CC BY, BY-SA or CC0). No faces or readable plates. Keep the originals outside the repo | any time; before U3 | nothing |
| U2 | **The three sheet tabs**, exported as CSV into `evals/dataset/sheet/`: `incidents.csv` (about 40 rows), `reports.csv` (about 100 rows), `photos.csv` (one row per photo). Columns below. Start from the files `uv run python -m app.evals import-sheet --write-template evals/dataset/sheet` writes | after task 7 lands (the template and guide exist) | task 7 |
| U3 | Run `prepare-photos`, then `import-sheet`, `version` and `validate` until it passes | after tasks 8 and 9 | U1, U2 |
| U4 | **Recording day 1:** `make evals-record` with `GEMINI_API_KEY` in `.env`, and the live dev worker **not** running that day. It stops cleanly when the daily budget pauses it (exit code 3). **Day 2:** the same command again, which records the rest | after task 15 and U3 | the key |
| U5 | Look at the dev results and the tune output. Copy the chosen thresholds into the settings defaults by hand (the spec says so). Accept the first test-split run as `baseline.json`. Decide the D11 cap from the dev numbers | after tasks 16 and 17 | U4 |

### Sheet columns (task 7 writes these headers and documents them in `evals/dataset/README.md`)

**`incidents.csv`**, one row per true incident:

| Column | Required | Values |
|---|---|---|
| `incident_id` | yes | `inc-001` … |
| `damage_type` | yes | `fallen_tree`, `flooding`, `road_damage`, `downed_line` |
| `severity` | yes | `low`, `medium`, `high` |
| `urgent` | yes | `yes` / `no`: "a crew should go here first" |
| `true_lat`, `true_lon` | yes | where the damage is; inside `TOWN_BBOX` (D1) |
| `road_blocked`, `live_wire`, `structure_hit`, `vehicle_involved` | no | `yes` / `no` / blank (blank means not labelled) |
| `water_depth` | no | `none`, `shallow`, `deep` or blank |
| `hard_case` | no | one tag from the list above |
| `split` | no | `dev` / `test`; blank means the importer assigns it |
| `description`, `notes` | no | free text; `notes` explains a hard case |

**`reports.csv`**, one row per report:

| Column | Required | Values |
|---|---|---|
| `eval_id` | yes | `r001` … |
| `incident_id` | yes | a row of `incidents.csv` |
| `text` | one of text or photo | free text. A language model may draft it; the user sets every label |
| `photo` | one of text or photo | a filename in `photos.csv` |
| `location_source` | yes | `gps`, `exif`, `manual`, `landmark`, `none` |
| `lat`, `lon` | no | where the resident stood. **Blank with `gps`, `exif` or `manual`:** the importer places the resident 5–80 m from the true location (seeded) |
| `accuracy_m` | no | blank with `gps`: the importer draws 5–50 m (seeded) |
| `landmark_text` | with `landmark` | for example "near the school on Maple" |
| `offset` | yes | the time after the storm starts, as `h:mm` or seconds. Spread the storm over about 18 hours; the `time_window` case needs a gap over 12 h |
| `notes` | no | |

**`photos.csv`**: `file`, `source` (`own photo` or a URL), `author`, `licence`, `attribution`, `no_faces_or_plates` (`yes`).

### Coverage the validator enforces
The spec's minimums:
- at least 20 reports of each damage type;
- at least 12 urgent incidents;
- at least 15 single-report incidents;
- at least 10 incidents with 3 or more reports;
- at least 10 text-only and 10 photo-only reports.

Plus:
- one incident for each `hard_case` tag;
- **at least 5 urgent incidents in each split** (see Question 1).

**The `time_window` case:** the same underpass flooded on two nights, more than 12 h apart, is **two** true incidents at one spot.

**The split:** if `split` is blank, the importer assigns incidents to about 60% dev and 40% test, stratified by damage type and `urgent`, with a fixed seed. All reports of an incident share its split.

---

## Filling the cache: `evals record` (resumable across days)

`uv run python -m app.evals record [--split all] [--max-calls N] [--retry-failures]` (`make evals-record`).

It records through **the real live pipeline**, so photo re-encoding, the embedding text, repairs, the budget guard, rejected-key handling and `gemini_calls` accounting are all the worker's own code, never a copy.

1. **Guard and database.** `check_eval_database_url(record_database_url)`, then create and migrate if needed. It is never dropped.
2. **For each dataset item, in `offset` order:**
   - Compute `content_hash(text, photo_file_bytes, None)`.
   - **Skip** it when that hash already has a line in `extractions-<REPLAY_MODEL>-<PROMPT_VERSION>.jsonl` with the current embedding model. Also skip it when it is in `failures-…jsonl`, unless `--retry-failures` is passed.
3. **Submit** through the in-process intake (harness client, task 12):
   - `source=eval`;
   - `client_submission_id = rec:<prompt_version>:<eval_id>:<hash[:12]>`.

   A repeat returns the existing report, which is how a paused job from yesterday is found again.
4. **Run the live worker in-process** (`build_worker` with the real Gemini providers) until that report's job settles:
   - **`done`** → read the current succeeded extraction. Append one `CacheLine` (`content_hash`, `model`, `prompt_version`, `output` = `raw_output`, `embedding`, `embedding_model`, `latency_ms`, `recorded_at`). Then `flush` and `fsync`, so a crash loses at most the line being written.
   - **`failed`** → append `{content_hash, eval_id, error_code, recorded_at}` to `failures-…jsonl`.
   - **Deferred with `reason=rate_limit`** → sleep until `resumes_at` (at most 70 s, through an injected sleeper) and continue.
   - **Deferred with `reason=daily_budget`** → **stop cleanly**: print "Paused by the daily budget: N recorded today, M left; run again after <resumes_at>", and exit **3**.
   - **`MODEL_AUTH_REJECTED`** → stop and exit **2**, saying to fix the key. That report's job stays failed in the record database; `--retry-failures` resubmits it under a new attempt suffix (`…:r2`).
5. **`--max-calls N`** stops before starting a report once this run's `gemini_calls` sum reaches N, for sharing the day's quota.
6. **End:** print the recorded, failed, skipped and remaining counts, and exit 0 when nothing remains.

**Budget.** The guard counts only the record database's calls. Calls from the live dev worker on the same day are not seen, so the README and the command's start-up line say: don't run the live worker on a recording day, or pass `--max-calls`. Expect about 200–220 calls for 100 reports: generation plus embedding, plus repairs. That is the whole default budget of 200, so two days.

**Tests never call a model.** Task 15 runs the recorder with `tests/extraction/fakes.py` providers through `build_worker(providers=...)`, and pytest-socket blocks the rest.

---

## The eval run

`uv run python -m app.evals run --split dev|test|all [--orders N] [--single-report-cap 60]` (`make evals-run SPLIT=test`). It is replay only: `--mode live` is refused with "Only `record` calls a model" (see Decisions).

1. `validate` (including `dataset_version`). Then the **cache pre-check:** every item's hash must have a cache line or a recorded failure. Otherwise it aborts **before submitting anything**, listing the `eval_id` and hash of each miss, and says to run `record`.
2. Guard; drop, create and migrate `triage_eval`.
3. **Settings for the run:**
   - `EXTRACTION_MODE=replay`;
   - the current merge, priority and confidence settings (or a tune grid point);
   - a random per-run `SIMULATOR_TOKEN`;
   - `WORKER_CONCURRENCY=1`;
   - a temporary `MEDIA_LOCAL_DIR`;
   - no `GEMINI_API_KEY` (it is scrubbed from the settings object).
4. **Submit** each report of the split in `offset` order, through `TestClient(create_app(settings))` with the dependency overrides the API tests already use (`get_settings`, `get_session_factory`, `get_session`, `get_rate_limiter`, `get_media_store`). Each submission carries:
   - `X-Simulator-Token`;
   - `source=eval`;
   - `client_submission_id = eval:<run_id>:<eval_id>`;
   - `simulated_received_at = 2026-01-15T08:00:00Z + offset + index ms`. The millisecond makes every `received_at` unique, so rank ties never fall through to a random UUID.

   After each submission, `run_once` and `drain` until the queue has nothing pending or running, so the order is deterministic.
5. **Collect** the final state through `EvalRepository`, then compute the metrics (next section). A logging handler counts `hit MERGE_MAX_CANDIDATES` warnings during the run; the count must be 0.
6. **The D11 experiment:** compute urgent-in-top-10 again over the same rank keys, with `apply_single_report_cap(priority, report_count, cap=60)`, which is `min(priority, 60)` for incidents with exactly one active report. Both numbers go in the results. This equals a real cap, because the score is a capped sum and the cap is a `min` on the final score.
7. **`--orders N`:** re-runs with N seeded shuffles of the **submission order**. Each report keeps its own `received_at`, so this models out-of-order delivery. Reports the mean, min and max of every metric. Headline numbers always use the fixed order on `test`.
8. **Write** `evals/results/<date>-<sha7>-<split>-replay.json` and `.md`. The `.md` shows the targets next to each result, as goals and not as pass/fail.

### Metrics: exactly what is counted (every one stored as numerator and denominator)

| Metric | Numerator / denominator |
|---|---|
| Merge precision (pairwise) | TP / (TP + FP) over unordered report pairs in the split. Predicted incident = the active link's incident, following `merged_into_id`. With no predicted pairs, `null` and "n/a" |
| Merge recall (pairwise) | TP / (TP + FN) |
| Damage type accuracy | reports whose current succeeded extraction's `damage_type` equals `label.damage_type` / all reports in the split. No succeeded extraction counts as wrong. Plus the 4×5 confusion matrix (the fifth column is "no extraction") and macro-F1 over the four types |
| Urgent in the top 10 | urgent hits / `min(10, urgent true incidents in the split, open incidents)`. Open incidents are ranked with `rank()`. Each predicted incident maps to the true incident holding most of its reports (a tie goes to the true incident of its earliest report by `received_at`). Only the first predicted incident per urgent true incident counts. Duplicates waste slots. Also reported as "k of 10" |
| Same, with the single-report cap (D11) | the same denominator |
| Location error (GPS) | for each predicted incident with at least one `gps` report: `ST_Distance` on geography from the centroid to the mapped true location. Median and p90, with the count of incidents measured |
| Extraction failures | reports with no succeeded extraction / all reports. **`DEFERRED` failed rows are not counted** as failed attempts either (week-2 finding). Split into "recorded model failures" (hash in the failures file) and "unexpected", which must be 0 |
| Below confidence (D9) | reports whose current extraction has `confidence < EXTRACTION_MIN_CONFIDENCE` / reports with a succeeded extraction. Plus accuracy in the confidence buckets [0, 0.4), [0.4, 0.7), [0.7, 1] for tuning the threshold later |
| Candidate cap hits | count of `hit MERGE_MAX_CANDIDATES` warnings; must be 0 |

**The results file** also records:
- the git SHA, plus `dirty: true` when the tree has changes (such a run can't become the baseline);
- `dataset_version`, the split, `REPLAY_MODEL`, `PROMPT_VERSION` and the embedding model;
- the merge thresholds and `EXTRACTION_MIN_CONFIDENCE`;
- the SHA-256 of `rules.yaml`;
- the SHA-256 of the cache file;
- the received-time base;
- the order seed or seeds, and the run time.

### `evals tune` (dev only)
- **The grid:** `MERGE_MAX_DISTANCE_M` ∈ {50, 75, 100, 150, 200, 300} × `MERGE_MIN_SIMILARITY` ∈ {0.60, 0.65, …, 0.90} × `MERGE_TIME_WINDOW_H` ∈ {3, 6, 12, 24}, which is 168 points.
- It runs on `triage_eval`: migrated once, then truncated between points.
- **The choice:** the highest recall with precision ≥ 0.90. Ties go to the smaller distance, then the higher similarity, then the shorter window (the conservative choice). If no point reaches 0.90, `chosen` is `null` and it exits 1.
- It writes `evals/results/<date>-tune.json` with the full grid.
- `--split test` is refused. `--grid small` (2×2×1) exists for tests.
- About 20–30 minutes locally. It never edits settings.

### pytest and CI (Feature 11 later)
- `tests/evals/test_eval_baseline.py` is marked `eval`. It runs `run --split test` against the test database through the same harness and fails if:
  - any rate metric is more than **2 percentage points** below `baseline.json`;
  - location error is more than 10% above the baseline median;
  - unexpected failures, or cap hits, are above 0.

  The targets are printed, never enforced. It **skips with a reason** while `reports.jsonl` or `baseline.json` doesn't exist yet.
- `tests/storm/` end-to-end tests are marked `storm`.
- **The default `uv run pytest` excludes both** (`-m "not eval and not storm"`), so `make test` stays fast. `make test-evals` runs `-m "eval or storm"`.
- **What Feature 11's CI runs:** `uv run pytest` plus `uv run pytest -m "eval or storm"`, on a Postgres service built from `db/`, with:
  - `EXTRACTION_MODE=replay`;
  - **no secrets**: no `GEMINI_API_KEY` (the eval and storm settings scrub it anyway), and a `SIMULATOR_TOKEN` generated per run inside the harness;
  - the committed `evals/cache` files only.

  pytest-socket stays on, and the storm's subprocesses talk only to 127.0.0.1. A guard test asserts both tools refuse live mode.

---

## The storm

`uv run python -m app.storm run --reports 500 --duration 10m [--seed 42] [--speed 1.0] [--concurrency 3] [--workers 1] [--time-scale 36] [--chaos kill-worker --chaos-at 0.4 --chaos-down 10s] [--resubmit-rate 0.05]`.

Replay only. `--concurrency` is the number of HTTP submitter threads; `--workers` is the number of worker processes.

**The stack it starts for itself:**
- Guard; drop, create and migrate `triage_storm_eval`.
- Start the **api** as a subprocess: `uvicorn app.main:create_app --factory --host 127.0.0.1 --port <free>`.
- Start **N worker** subprocesses: `python -m app.worker.main`.
- **The environment for both:**
  - `DATABASE_URL` = the storm database;
  - `EXTRACTION_MODE=replay`;
  - a random `SIMULATOR_TOKEN`;
  - `REPLAY_CACHE_DIR`;
  - a temporary `MEDIA_LOCAL_DIR` under `evals/runs/<run_id>/`, which the api and worker share;
  - `QUEUE_LEASE_S=10`, so a killed worker's jobs return quickly (the heartbeat from week-3 task 1.1 keeps healthy jobs alive);
  - `GEMINI_API_KEY` removed;
  - stdout and stderr to `evals/runs/<run_id>/{api,worker-N}.log`.
- Wait for `GET /api/v1/health` to answer. Always terminate the children in a `finally` block.

This never touches the dev database. A `--stack compose` mode for the dispatcher-screen demo is task 30, cut first.

**Generation (pure, seeded):**
- About `reports × 120 / 500` storm incidents inside `TOWN_BBOX`: 70% along 4 seeded "corridor" segments, 30% uniform.
- Report counts per incident: 1 (45%), 2 (22%), 3 (13%), 4–10 (the rest), adjusted to sum to exactly `--reports`.
- **Content** is drawn from dataset items of the same `label.damage_type` that have a **cache success**. The storm pool is cut (see Decisions).
- The resident position gets 5–80 m of noise on a random bearing. GPS accuracy is 5–50 m.
- **Arrivals:** a rising rate, a peak at about 40% of `--duration`, then a long tail. Each incident's reports come after its first.
- **The received time:** `simulated_received_at = start + offset × time_scale`, so by default 10 real minutes is 6 storm hours, which exercises the 12 h window (R3).
- `--speed` scales the real-time schedule only.
- **Resubmits** (`--resubmit-rate`): half within 1 s of the first send, while it is still being processed (edge case 8), and half 5–30 s later.

**Running:**
- The submitter threads send at the scheduled times: multipart with the photo file bytes as stored, `X-Simulator-Token`, `source=simulator`, `client_submission_id = sim:<run_id>:<n>`.
- A connection error is retried with the **same** ID, which is safe because intake is idempotent.
- The client tallies the accepted IDs (201 or 200) and every non-2xx response.
- **`--chaos kill-worker`:** once `chaos-at` of the reports are sent, SIGKILL worker 1 (`Popen.send_signal`), wait `--chaos-down`, then start it again.
- A 1 s sampler records the queue depth.
- After the last send, wait until no storm job is pending or running, with a timeout of 3 × the lease + 120 s. On a timeout, the waiting jobs are reported as lost.

**The checks**, every one filtered to `client_submission_id LIKE 'sim:<run_id>:%'`:

| Check | Pass condition |
|---|---|
| Accepted = stored | the unique accepted IDs from the client tally = the `reports` rows; resubmits created no rows |
| 0 lost | every report has exactly one `queue_jobs` row (by `dedupe_key`) with `status = done` **and** exactly one active `incident_reports` row |
| 0 duplicates | no `dedupe_key` has more than one job; no report has more than one active link; **no report has more than one placement event**, meaning a `create` or `merge` event whose `evidence->>'report_id'` is that report (absorbed-incident merges re-link reports legitimately and carry `moved_report_ids` instead; see Question 2) |
| 0 failed | no job has `status = failed`; each `REPLAY_CACHE_MISS` is listed by content hash |
| Cap never fired | 0 `hit MERGE_MAX_CANDIDATES` lines across the worker logs (week-2 finding) |

**Also reported** (cut before the checks if time runs short):
- reports per minute;
- submit-to-placed latency, from `reports.created_at` to the first link's `created_at`, both server clocks: median and p95;
- the max queue depth;
- storm merge precision and recall against the generator's truth, labelled "storm (synthetic)".

**Output:** `evals/results/<date>-<sha7>-storm-replay.json`. The exit code is non-zero if any check fails.

---

## Tasks

Write the test first in every task. Paths are relative to `backend/` unless they start with `evals/` or are root files. No task touches more than 3 files.

### Phase 2a: prerequisites (unblock everything else)

| # | Task | Files | Test |
|---|---|---|---|
| 1 | Eval settings: `eval_database_url`, `storm_database_url`, `record_database_url`, `replay_cache_dir` (`Path("../evals/cache")`), `replay_model` (falls back to `gemini_model` when unset), `evals_dir` | `app/config.py`, `tests/test_config_evals.py` | The defaults; the env vars override; `replay_model` falls back to `gemini_model`; none of them is in the public `/config` output |
| 2 | `app/db/maintenance.py`: move `create_database`, `drop_database`, `truncate_all` and `alembic_config` out of conftest, and add `migrate_head(url)` and `check_eval_database_url(url, *, database_url, test_database_url)`. Conftest imports them (behaviour unchanged) | `app/db/maintenance.py`, `tests/conftest.py`, `tests/test_db_maintenance.py` | The guard refuses `triage`, `triage_test`, a name not ending in `_eval`, and a URL equal to `DATABASE_URL`; it accepts `triage_eval`. Create, migrate and drop a scratch `_eval` database: `alembic_version` is at head afterwards. The full suite still passes (conftest parity) |
| 3 | Simulator access (intake task 10, simulator half): `get_intake_access(settings, x_simulator_token header)` gives `simulator=True` only when `SIMULATOR_TOKEN` is set and the header matches under `hmac.compare_digest`. A header sent while the setting is unset is ignored. The passcode half stays with Feature 11 (the docstring says so) | `app/api/intake_access.py`, `tests/test_intake_access.py`, `tests/test_reports_api.py` | Unit: a valid token, a wrong one, a missing header, unset setting plus header, and an empty-string setting. API: with the token, 15 requests in a minute are all 201 (no rate limit), and `source=eval`, `simulated_received_at` and `sim:x:1` are accepted, with `received_at` stored as sent; without the token, `source` gives 422 and the 11th request gives 429 |
| 4 | `ReplayCache` (extraction task 19): `CacheLine` (pydantic: `output` validated as `ExtractionOutput`, the embedding exactly 768 long); `load(dir, prompt_version, model, embedding_model)` reads every `extractions-*-<prompt_version>.jsonl` and keeps the matching model and embedding model; `lookup(hash)`. Two lines for one hash with different outputs fail at load | `app/extraction/replay_cache.py`, `tests/extraction/test_replay_cache.py` | Hit and miss; lines for another model, prompt or embedding model are ignored; a malformed line fails naming `file:line`; a 767-long embedding is rejected; a conflicting duplicate fails and an identical one is tolerated; a missing directory raises `ReplayCacheMissing`. The fixture file is written in `tmp_path` by the test, not committed |
| 5 | The JSONL hit path (extraction task 23, replay half): in replay mode, `check_cache` tries the database, then `ReplayCache`. A JSONL hit is written by `persist_and_place` as a new row with `source_extraction_id` NULL, the recorded `model`, `latency_ms` and embedding, and `gemini_calls = 0`. `REPLAY_CACHE_MISS` is added to `JOB_ENDING_ERROR_CODES`, so a miss fails the job at once (R5). `build_manager` loads the cache in replay mode; a missing directory exits at startup with a settings error | `app/managers/extraction_manager.py`, `app/worker/wiring.py`, `tests/test_extraction_replay_jsonl.py` | A JSONL hit → a succeeded row as described, placed, with 0 calls to the fake model and embedder. A second report with the same hash → a database copy (`source_extraction_id` set). A miss in both → `REPLAY_CACHE_MISS` on the **first** attempt, the job `failed`, the report placed unclassified, and 0 provider calls. Live mode never reads the JSONL (a planted line is ignored, and the fake model is called). Replay with no cache directory → `WorkerSettingsError` |

### Phase 2b: the dataset

| # | Task | Files | Test |
|---|---|---|---|
| 6 | Dataset model: `DatasetReport` and `Label` (pydantic, strict, with `hard_case` as an enum); `load_reports(path)` with line-numbered errors; `dataset_version(dir)` | `app/evals/__init__.py`, `app/evals/dataset.py`, `tests/evals/test_dataset.py` | A good line round-trips; an unknown damage type names its line; `audio` set is rejected; `dataset_version` changes when one photo byte changes and doesn't depend on file listing order |
| 7 | Sheet importer and template: `write_template(dir)` writes the three CSV headers; `import_sheet(dir, seed)` joins the tabs, copies the incident labels onto reports, generates missing resident positions (5–80 m) and accuracies (5–50 m), parses `h:mm` or seconds, assigns missing splits (stratified, seeded), and returns reports plus the `LICENSES.md` text. The labelling guide and column reference go in `evals/dataset/README.md` | `app/evals/sheet.py`, `tests/evals/test_sheet.py`, `evals/dataset/README.md` | The template headers equal the documented columns; a generated position is 5–80 m from the true point (haversine) and inside the bbox; the same seed gives the same output; the splits keep each incident whole and come within one incident of 60/40 for each damage type; `urgent=yes` on the incident becomes `label.urgent=true` on every report; an unknown `incident_id` and a photo missing from `photos.csv` are errors naming the CSV row |
| 8 | Photo preparation: `prepare(src_dir, dest_dir)` applies `exif_transpose`, strips all metadata, resizes the long side to ≤ 1280, saves JPEG at q80, lowers the quality until ≤ 500 KB, and slugifies filenames. It refuses to overwrite a destination file whose bytes would change unless `--force` is passed (changing bytes changes hashes) | `app/evals/photos.py`, `tests/evals/test_photos.py` | A generated JPEG with GPS EXIF comes out with an empty `getexif()`; a 4000×3000 input comes out at 1280 px on the long side; a noisy large input ends ≤ 500 KB; HEIC input works (pillow-heif is already a dependency); re-preparing the same input is byte-identical, so it is idempotent |
| 9 | Validator: line schema; every photo exists; licence rows and allowed licences; incident consistency (one damage type, severity, urgency and split per `true_incident_id`, and true points within 1 m); every point in the bbox; coverage minimums; one incident per `hard_case` tag; ≥ 5 urgent incidents per split; photo limits (size, total, no EXIF, name pattern); `dataset_version` current; with `cache=` set, each item's hash is covered by a cache line or a recorded failure. Returns `Problem(code, where, message)` items; errors fail and warnings don't | `app/evals/validate.py`, `tests/evals/test_validate.py`, `tests/evals/helpers.py` | `helpers.build_dataset(tmp_path, ...)` makes a valid minimal dataset with tiny generated photos and relaxed minimums (passed in), and the valid one passes. Each rule fails on its own broken copy: two true locations for one incident (spec test); 11 urgent; a photo with no licence row (edge case 12); a `CC-BY-NC-4.0` row; a 600 KB photo; EXIF present; a stale version; a missing hard case; one split with 4 urgent; an uncovered hash with `cache=` |

### Phase 2c: measuring

| # | Task | Files | Test |
|---|---|---|---|
| 10 | Pure metrics: `pairwise(pred, true) -> Ratio(num, den)` ×2; `type_accuracy(...)` with the confusion matrix and macro-F1; `map_to_truth(...)` (majority, ties to the earliest report); `urgent_in_top(ranked_keys, mapping, urgent, k)` built on `rank()` and `urgent_in_top_k()`; `location_error(...)` (median, p90, n); `confidence_table(...)`; `apply_single_report_cap(keys, counts, cap)` | `app/evals/metrics.py`, `tests/evals/test_metrics.py` | Hand-built groupings with hand-calculated P/R (including one predicted incident mixing two true ones, edge case 3); no pairs → `None`; a missing extraction counts wrong and lands in the fifth confusion column (edge case 6); one urgent true incident split into two predicted ones counts once (edge case 4); 7 urgent and 15 open incidents give denominator 7 (edge case 10); the cap of 60 moves a single-report 70 below a two-report 65; priority ties ordered by `received_at`, then `id`, the same across 5 shuffled inputs (edge case 5); median and p90 of known lists |
| 11 | `EvalRepository`: `report_states(source, id_prefix)` gives each report's predicted incident (active link, following `merged_into_id`), current succeeded extraction (R13 order), confidence and type; `failed_attempts(...)` excludes rows whose `error` starts with `DEFERRED:`; `open_rank_keys()` via `PriorityRepository.rank_keys`; `report_counts(ids)`; `centroid_distances(incident→(lon, lat))` with `ST_Distance` on geography; `job_counts(prefix)` | `app/repositories/eval_repository.py`, `tests/test_eval_repository.py` | Seeded with factories: a soft-deleted link is ignored; an absorbed incident's reports map to the survivor; the newest succeeded extraction wins and an older one or a failed row is ignored; a `DEFERRED:` failed row is not counted (week-2 finding); a centroid 40 m east of the true point measures 40 ± 0.5 m; closed and merged incidents aren't in the rank keys |
| 12 | Harness core: `EvalHarness(settings, session_factory, media_dir)` builds the replay settings (token, concurrency 1, no key), `TestClient(create_app(...))` with the overrides, and `build_worker(...)`; `submit(item, received_at)` → `report_id`; `settle()` runs `run_once` and `drain` until nothing is pending or running; `run(items, order) -> FinalState`; a logging handler counts cap warnings; `precheck(items, cache, failures)` | `app/evals/harness.py`, `tests/evals/test_harness.py` | On the task 9 fixture dataset (8 reports, 4 true incidents) with a fixture cache built from `tests/merge/helpers.vector_with_similarity`: the expected incidents form (the two near reports merge; the `near_but_separate` pair doesn't); the `time_window` pair 20 h apart by `simulated_received_at` stays two incidents (edge case 9 under R3); 0 provider calls (the replay-only providers raise if called); 5 runs give identical groupings and identical rank order (edge case 5); `precheck` with one hash removed returns that `eval_id` and hash and nothing is submitted (edge case 1); a recorded failure → the report is unclassified and counted as a recorded model failure, not an unexpected one; a monkeypatched `max_candidates=1` makes the cap counter greater than 0 |
| 13 | Results: the `EvalResults` model (every metric as `{num, den, value}`); `results_path(date, sha, split)`; `write(results)` → `.json` plus `.md` (a targets column); `compare(baseline, current, tolerance_pts=2.0) -> list[Regression]`; `git_state()` (short SHA, dirty) | `app/evals/results.py`, `tests/evals/test_results.py` | A JSON round-trip; the file names match the spec; a 3-point drop in precision is a regression and exactly 2.0 isn't (spec test); unexpected failures or cap hits greater than 0 are always regressions; a dirty tree is flagged; the `.md` shows "target ≥ 0.90" next to the value and never "pass" |
| 14 | `evals` CLI skeleton: argparse subcommands (`import-sheet [--write-template]`, `prepare-photos`, `version`, `validate [--cache]`; `record`, `run` and `tune` stubs wired in tasks 15–17); exit codes 0/1/2/3; `--mode live` is refused with the message; Makefile targets | `app/evals/__main__.py`, `Makefile`, `tests/evals/test_cli.py` | Parsing each subcommand; `run --mode live` exits 2 naming `record`; `validate` on the fixture dataset exits 0 and on a broken one exits 1 listing the problems; an eval database URL equal to `DATABASE_URL` exits 2 before connecting |
| 15 | Recorder (`evals record`), as designed above: live pipeline in `triage_record_eval`, skip cached hashes, `CacheLine` appended with fsync, a failures file, the rate-limit wait, the daily-budget stop (exit 3), rejected-key stop (exit 2), `--max-calls`, `--retry-failures` | `app/evals/record.py`, `app/evals/__main__.py`, `tests/evals/test_record.py` | With fake providers on the test database: 3 items → 3 lines whose `content_hash` equals `content_hash(text, file bytes, None)` and whose lines load through `ReplayCache`. Run again → 0 submissions and 0 fake calls. Usage seeded at the daily budget → exit 3, the lines so far kept, and the next run (budget reset by moving the seeded rows' `created_at` to yesterday) finishes the rest (edge case 2). A `rate_limit` deferral → the injected sleeper is called once, then recording continues. A fake that always returns invalid output → a failures line with `INVALID_OUTPUT`. A fake 401 → exit 2. `--max-calls 2` stops after the first item (2 calls). The record database guard refuses `triage_test` |
| 16 | `evals run`: validate, precheck, fresh `triage_eval`, harness, metrics, the D11 experiment, `--orders N`, write the results; prints the `.md` summary | `app/evals/run.py`, `app/evals/__main__.py`, `tests/evals/test_run.py` | On the fixture dataset (with the URL guard bypassed by injecting the test engine): the results file has every metric with numerator and denominator, the thresholds, rules hash, cache hash and `dataset_version`; both D11 numbers are present; `--orders 3` reports a mean, min and max, with min ≤ mean ≤ max (edge case 11); a stale `dataset_version` aborts before any database work |
| 17 | `evals tune` (dev only): migrate once, truncate between points, the grid, the selection rule, `tune.json`; `--grid small` | `app/evals/tune.py`, `app/evals/__main__.py`, `tests/evals/test_tune.py` | The tiny grid on the fixture: it picks the highest recall with precision ≥ 0.90 (spec test); the tie rule picks the smaller distance; a grid where nothing reaches 0.90 → `chosen: null` and exit 1; `--split test` exits 2; the file lists every grid point |
| 18 | The baseline gate in pytest: `tests/evals/test_eval_baseline.py` (marked `eval`; skips with a reason when the dataset or baseline is missing); the `eval` and `storm` markers and `-m "not eval and not storm"` in `addopts`; `make test-evals` | `tests/evals/test_eval_baseline.py`, `pyproject.toml`, `Makefile` | With a fixture baseline copied into `tmp_path` and a monkeypatched evals directory: passes as is, and fails when the baseline precision is raised by 3 points. `uv run pytest` collects 0 `eval` tests; `uv run pytest -m eval` collects it |
| 19 | Guards and docs: the purity guard for `app/evals/{dataset,metrics,results}.py`, the rule functions of `validate.py` and `sheet.py`, and `app/storm/{generate,checks}.py` (no `sqlalchemy`, `app.models`, `app.repositories`, `app.db`); `.env.example` (the six settings, `SIMULATOR_TOKEN` explained); `CLAUDE.md` command rows and a layout line ("`app/evals` and `app/storm` reach the system only through intake, `build_worker` and their repositories; only `evals record` calls a model") | `tests/test_layer_imports.py`, `.env.example`, `CLAUDE.md` | The guard passes now and fails on a planted `import sqlalchemy` (checked by hand once); `make lint` passes |

**Checkpoint after phase 2 (needs U1–U5):**
- `make evals-run SPLIT=dev` and `SPLIT=test` write results files with real numbers.
- `evals tune` has run, and the D11 decision is recorded with both numbers.
- `baseline.json` is committed.
- No model was called after recording; the recorder is the only path that can, and its tests prove the others refuse.

### Phase 3: the storm replay

| # | Task | Files | Test |
|---|---|---|---|
| 20 | Storm generator: `generate(params, content_pool, bbox, seed) -> StormPlan` (incidents, reports with content refs, positions, offsets, received times, resubmits, truth) | `app/storm/__init__.py`, `app/storm/generate.py`, `tests/storm/test_generate.py` | The same seed gives an identical plan and another seed doesn't; exactly `--reports` reports; every point is in the bbox; resident noise is 5–80 m; the arrival peak falls in 30–50% of the duration; each incident's first report comes before its others; the resubmit count is `round(rate × n)`, half of them within 1 s; content only from cached items of the same damage type; `received_at` spans `duration × time_scale` |
| 21 | `StormRepository`: `stored_count(prefix)`, `lost(prefix)` (reports without exactly one `done` job and one active link), `duplicates(prefix)` (dedupe keys with more than one job, reports with more than one active link, more than one placement event by `evidence->>'report_id'`), `failed(prefix)` with content hashes, `latencies(prefix)`, `queue_depth(prefix)` | `app/repositories/storm_repository.py`, `tests/test_storm_repository.py` | Seeded states: a clean run → all empty; a report with no job → lost; a job still `pending` → lost; a failed job with `REPLAY_CACHE_MISS` → listed by its report's `content_hash`; two placement events for one report → a duplicate, while an absorbed merge's `moved_report_ids` is **not** counted; another run's prefix is ignored |
| 22 | Pure checks: `evaluate(tally, repo_results, cap_hits) -> StormReport` (the five checks with pass/fail and details); `count_cap_hits(log_paths)`; the exit code | `app/storm/checks.py`, `tests/storm/test_checks.py` | Accepted 500 versus stored 499 fails "accepted = stored"; one cap log line fails "cap never fired"; everything at 0 passes with exit 0; any failure gives exit 1 and lists details |
| 23 | Process control: `StormStack(db_url, run_dir, env)` with `start_api()` (a free 127.0.0.1 port, waits for `/health`), `start_worker(i)`, `kill_worker(i)` (SIGKILL), `restart_worker(i)` and `stop_all()` (always run in `finally`). The environment builder adds replay mode, the token, the lease and media dir, and removes `GEMINI_API_KEY` | `app/storm/processes.py`, `tests/storm/test_processes.py` | (marked `storm`) Against a scratch database: the api answers `/health`; a worker started and SIGKILLed has exited with `-9`; `stop_all` leaves no child alive; the built environment never contains `GEMINI_API_KEY` even when the parent has it; `EXTRACTION_MODE` is `replay` |
| 24 | Submitter: `Submitter(client, token, plan, concurrency, speed)` sends at the scheduled times on threads, does the resubmits, retries connection errors with the same ID, and tallies accepted IDs, status codes and send times; a progress callback (for chaos) | `app/storm/submit.py`, `tests/storm/test_submit.py` | Against `TestClient` (an `httpx.Client`, no socket) on the test database: 10 planned plus 2 resubmits → 10 unique accepted and the resubmits answered 200 with the original `report_id`; two threads sending the same ID at once give one report (edge case 8); a scripted connection error then success yields one report; `speed=10` finishes in a tenth of the planned time (with a fake clock) |
| 25 | Runner and CLI: `run_storm(args)` → guard, fresh `triage_storm_eval`, stack up, generate (content from the cache-covered dataset), submit, chaos at `chaos-at` (kill, wait, restart), sample queue depth, wait for empty (with a timeout), checks, extra stats, synthetic merge P/R (`metrics.pairwise`), write the results, exit code | `app/storm/runner.py`, `app/storm/__main__.py`, `tests/storm/test_storm_e2e.py` | (marked `storm`; real subprocesses; scratch database; fixture dataset and cache) `--reports 50` passes every check (spec happy-path test). A planted cache miss (one content's line removed) → "0 failed" fails, its hash is listed, exit 1 (edge case 1). A timeout with a stuck job → reported as lost, not hung |
| 26 | Docs and wiring: `make storm` (500, chaos, defaults); `.gitignore` adds `evals/runs/`; the `CLAUDE.md` command rows for both tools | `Makefile`, `.gitignore`, `CLAUDE.md` | `make help` lists the targets; `make lint` passes |
| 27 | The chaos test: `--reports 50 --chaos kill-worker --chaos-at 0.4 --chaos-down 2s --resubmit-rate 0.1`, with `QUEUE_LEASE_S=3` | `tests/storm/test_storm_chaos.py` | (marked `storm`) 0 lost, 0 duplicates, 0 failed, accepted = stored, and 0 cap hits (spec edge-case test; edge case 7). Repeated 3 times in one test run. **Needs week-3 task 1.1 (heartbeat)** |
| 28 | **(Checkpoint, not code)** The real run on the labelled dataset: `make storm` (500 reports, kill-worker at 0.4, resubmit 0.05); commit `evals/results/<date>-<sha7>-storm-replay.json` | none | every check passes; the cap never fired |

**Cut-first extras (only if time remains):**

| # | Task | Files | Test |
|---|---|---|---|
| 29 | Extra storm reports: reports per minute, the latency median and p95, max queue depth, storm synthetic merge P/R in the results file | `app/storm/runner.py`, `tests/storm/test_storm_e2e.py` | present in the file with their sample counts |
| 30 | `--stack compose`: use the running compose api (`localhost:8000`, `SIMULATOR_TOKEN` from `.env`) for the dispatcher-screen demo; chaos via `docker compose kill worker` / `docker compose start worker`; the checks read `DATABASE_URL`, filtered by run ID. It refuses without `--i-know-this-writes-to-dev` | `app/storm/processes.py`, `tests/storm/test_processes.py` | the command lines built for compose (no Docker in the tests); refuses without the flag |

Task 29's latency and depth are listed in the runner already as cheap queries. If phase 3 runs long, they are dropped from the results file, never the five checks.

---

## Parallel or sequential

| Work | Can run in parallel with | Must wait for |
|---|---|---|
| 1 | 3, 4, 6, 10 | none |
| 2 | 3, 4, 6, 10 | 1 |
| 3 | 1, 2, 4, 6–10 | none |
| 4 | 1–3, 6–10 | none |
| 5 | 6–10 | 1, 4 |
| 6 → 7 | 8, 10 | 7 waits for 6 |
| **U2 (labelling)** | all code tasks | 7 (template and guide) |
| 8 | 6, 7, 9, 10 | none |
| 9 | 10, 11 | 6, 8 (photo checks share the limits) |
| **U3** | | 8, 9, U1, U2 |
| 10 | 11 | none (pure) |
| 11 | 10, 12 | 2 |
| 12 | 13 | 3, 5, 9 (`helpers.py`), 11 |
| 13 | 12 | 10 |
| 14 | 12, 13 | 9 |
| 15 | 16 (different files, the same `__main__.py`: one builder or merge carefully) | 3, 12, 14 |
| **U4 (recording, two days)** | 16–27 | 15, U3 |
| 16 → 17 | sequential (both touch `__main__.py`) | 12, 13, 14 |
| 18 | 17 | 16 |
| 19 | anything after 10 | 10, 20 (for the storm modules; it can add them later) |
| **U5** | phase 3 | 16, 17, U4 |
| 20 | 21–24 | 10 (`pairwise` for the truth format) |
| 21, 22 | 20, 23, 24, each other | 2 |
| 23 | 20–22, 24 | 1, 2 |
| 24 | 20–23 | 3 |
| 25 → 26 | sequential | 20–24, 12 (content pool loading) |
| 27 | | 25, **week-3 task 1.1 (heartbeat)** |
| 28 | | 27, U4 |
| 29, 30 | | 25 |

**The critical path:** 6 → 7 → U2 (about 4 h of the user's time) → U3 → 15 → U4 (two days of quota) → 16 → U5. Build tasks 1–5 and 10–14 while the user labels. **Phase 3 doesn't need the real cache** until task 28: tasks 20–27 run on the fixture dataset, so they can be built during the two recording days.

---

## Testing plan: spec edge cases → tests

| # | Edge case | Test |
|---|---|---|
| 1 | Replay cache miss | `test_extraction_replay_jsonl.py::test_miss_in_both_fails_first_attempt_with_no_provider_calls`; `test_harness.py::test_precheck_lists_missing_hashes_and_submits_nothing`; `test_storm_e2e.py::test_planted_cache_miss_fails_and_lists_hash` |
| 2 | Quota runs out while recording | `test_record.py::test_daily_budget_stops_cleanly_then_resumes_next_day`, `::test_rate_limit_waits_then_continues` |
| 3 | A predicted incident mixes two true ones | `test_metrics.py::test_mixed_incident_maps_to_majority_and_counts_every_wrong_pair`, `::test_mapping_tie_goes_to_earliest_report` |
| 4 | An urgent incident split in two | `test_metrics.py::test_duplicate_urgent_prediction_counts_once` |
| 5 | Priority ties | `test_metrics.py::test_rank_ties_by_received_at_then_id`; `test_harness.py::test_five_runs_same_groupings_and_order` |
| 6 | A failed extraction | `test_metrics.py::test_missing_extraction_is_wrong_and_in_fifth_column`; `test_harness.py::test_recorded_failure_counts_as_model_failure_not_unexpected` |
| 7 | Worker killed mid-transaction | `test_storm_chaos.py::test_kill_worker_loses_nothing` (×3), plus week-3 task 1.1's lease and heartbeat tests |
| 8 | A resubmit while the first copy is processing | `test_submit.py::test_concurrent_same_id_gives_one_report`; the resubmits in `test_storm_chaos.py` |
| 9 | Time window (testable under R3) | `test_harness.py::test_time_window_pair_stays_separate`; `test_validate.py::test_missing_time_window_hard_case_fails` |
| 10 | Fewer than 10 open or urgent incidents | `test_validate.py::test_fewer_than_12_urgent_rejected`, `::test_split_with_4_urgent_rejected`; `test_metrics.py::test_top_k_denominator_is_min` |
| 11 | Arrival-order dependence | `test_run.py::test_orders_reports_mean_min_max` |
| 12 | A photo licence problem | `test_validate.py::test_photo_without_licence_row_rejected`, `::test_nc_licence_rejected` |
| W2 | `DEFERRED` rows aren't failures | `test_eval_repository.py::test_deferred_failed_rows_not_counted` |
| W2 | The candidate cap never fires | `test_harness.py::test_cap_warning_is_counted`; `test_checks.py::test_cap_log_line_fails_check`; `test_storm_chaos.py` asserts 0 |

**Spec testing criteria:**

| Criterion | Where it's tested |
|---|---|
| `validate` passes on the committed dataset | U3, then `test_eval_baseline.py` validates it first |
| `run --split test` with no network | task 18; pytest-socket is on; the providers are replay-only |
| Each metric against a hand-built example | task 10 |
| `storm --reports 50` | task 25 |
| `tune` on a tiny grid | task 17 |
| A cache miss makes no HTTP call | task 5 (fake providers counted at 0) |
| Chaos plus resubmit 0.1 | task 27 |
| An urgent incident split in two | task 10 |
| Ties identical across 5 runs | task 12 |
| An inconsistent `true_incident_id` | task 9 |
| A 3-point drop fails | task 13 |

---

## Gate 2 checklist

- [x] Every must-have maps to tasks:

  | Spec requirement | Tasks |
  |---|---|
  | 1. Dataset | 6, 7, 8, U1–U3 |
  | 2. Validator | 9 |
  | 3. Recording | 15 |
  | 4. Replay | 4, 5 |
  | 5. Harness | 12, 16 |
  | 6. Metrics | 10, 11 |
  | 7. Results file | 13, 16 |
  | 8. pytest | 18 |
  | 9. Storm | 20–28 |
  | 10. Tune | 17 |

  Week-3's D11 experiment is in 10 and 16.
- [x] **The phase split matches `week-3.md`:** phase 2 is tasks 1–19 plus U1–U5; phase 3 is tasks 20–28, with 29–30 cut first.
- [x] R3, R5, R6, R12 and R13 each have a test that fails if ignored: tasks 12, 5, 3, 15 (hash parity) and 11.
- [x] **Tests never call a model:**
  - the recorder is tested with fakes;
  - replay-only providers raise if called;
  - pytest-socket blocks non-localhost;
  - the storm environment scrubs `GEMINI_API_KEY`.
- [x] **No run touches the dev or test database** (`check_eval_database_url`, task 2). Compose mode (task 30) is opt-in behind a flag.
- [x] No migration; the ORM models are unchanged; `test_model_drift.py` is unaffected.
- [x] **Layering:**
  - all SQL is in `eval_repository` and `storm_repository`;
  - the pure modules are guarded (task 19);
  - the composition roots reach the system only through intake, `build_worker` and repositories.
- [x] Reports and extractions are never written directly by eval code; everything enters through intake.
- [x] Tests first in every task; no task touches more than 3 files.
- [x] The user's work is listed with columns, order and dates. The CI contract for Feature 11 is written down.

---

## Decisions made without asking

- **The commands are `uv run python -m app.evals …` and `uv run python -m app.storm …`, plus `make` targets.** *Alternative:* `uv run evals …` as the spec writes it. That needs `[project.scripts]` and `package = true`, which changes how the image and `uv sync` build the backend. Not worth it for two commands.
- **The code lives in `backend/app/evals` and `backend/app/storm`; the data lives in `evals/` at the root.** *Alternative:* `backend/evals/`. Feature 11's hosted replay button needs the storm code in the image, and the compose mount and `REPLAY_CACHE_DIR` already point at the root `evals/`.
- **Three dedicated `_eval` databases** on the compose server: two recreated per run, and the record database persistent. *Why:* see "How a run gets a clean database".
- **The recorder goes through the real intake and live worker.** *Alternative:* call the extractor directly. That would copy the photo re-encoding, the embedding text, repairs and budget accounting, and they would drift. The record database also keeps the budget ledger, which makes "resume tomorrow" free.
- **Recorded permanent failures go to a committed `failures-*.jsonl`.** In replay they become a `REPLAY_CACHE_MISS`, which places the report unclassified, exactly as a live final failure does, so damage-type accuracy counts them wrong honestly. Any other miss aborts the run before submission. *Alternative:* exclude failed items (that would inflate accuracy), or store failure outputs in the cache line format (a change to Feature 3's reader).
- **`REPLAY_CACHE_MISS` ends the job on the first attempt.** R5 says a miss "fails the job". Retrying 5 times with backoff can't help and would delay the storm's failure check by minutes.
- **`evals run` has no live mode.** R5 makes recording the only model caller. A live eval would spend a day of quota per run.
- **The storm pool (`evals/storm/pool.jsonl`) is cut.** Recording it costs another full day of quota. The storm reuses dataset content, matched by damage type, with fresh positions. Many storm reports share a content hash, which also exercises the database-copy path.
- **`exif` reports are sent as EXIF facts in form fields; the photo files carry no EXIF.** This keeps the user's real photo locations out of the repo.
- **The importer fills in resident positions, GPS accuracy and splits when they are blank** (seeded). This cuts the labelling time; anything typed in the sheet wins.
- **Hard cases are tags** (`label.hard_case`), checked by the validator, not just free-text notes.
- **≥ 5 urgent incidents per split** is added to the coverage rules, so test-split top-10 means something (see Question 1).
- **Received times:** a fixed base, the `offset`, plus the item index in milliseconds. That gives deterministic, unique `received_at` values, so rank ties never reach the random UUID.
- **`--orders` shuffles the submission order and keeps each report's `received_at`.**
- **The D11 cap is measured post hoc** with `min(priority, 60)` on single-report incidents. Adopting it is a separate product change to the rules (see Question 7).
- **"0 duplicates" counts placement events** (`evidence->>'report_id'`), not every `merge` event that links a report, because absorption legitimately re-links reports.
- **The storm starts its own api and worker subprocesses** on `triage_storm_eval`, with `QUEUE_LEASE_S=10`. *Alternative:* the compose stack, as the spec's `docker compose kill worker` suggests. That writes to the dev database. Compose mode is task 30, cut first.
- **`eval` and `storm` tests are excluded from the default pytest run** and run with `make test-evals` and in CI. The storm tests spawn processes and take about a minute.
- **Location-error regression tolerance is 10% of the baseline median.** The spec's 2-point rule only fits rates.
- **Tune ties go to the conservative values** (smaller distance, higher similarity, shorter window).

## Risks

- **The schedule.** Tasks 1–19 are about 15 h and tasks 20–28 about 6 h, against week-3's 12–16 h for these two phases. This plan builds prerequisites week 3 didn't count: the simulator token, the JSONL cache, the maintenance move, and photo preparation. **Cut in this order:**
  1. 30 (compose mode);
  2. 29 (extra storm reports);
  3. 17 (tune moves to week 4, and thresholds stay at D7's values);
  4. `--orders`;
  5. the D11 experiment.

  The 0-lost and 0-duplicate checks are never cut.
- **Two days of quota.** A bad prompt found after recording means re-recording. Mitigation: before recording everything, run `record --max-calls 20` and look at those outputs.
- **Recording-day quota sharing.** The record database's guard doesn't see calls from the dev worker. Mitigation: the warning at start, plus `--max-calls`.
- **The heartbeat (week-3 task 1.1) may slip.** Without it, a 10 s lease can expire under a slow replay job, giving duplicate runs. Those are harmless by idempotency but noisy. The chaos test (27) waits for 1.1.
- **The test split is small** (about 16 incidents). Top-10 covers most of them, so that number is weak evidence. Question 1 covers it.
- **The subprocess tests are flaky on loaded CI runners** (ports, startup time). Mitigations: generous health-wait timeouts, a free-port helper, and `stop_all` in `finally`.
- **Photo bytes changing.** Re-running `prepare-photos` with a different Pillow version can change the bytes, and so every hash. Mitigations: `prepare` refuses to overwrite changed bytes without `--force`, and `validate --cache` catches it.
- **The labelling coverage.** 20 reports per damage type and ≥ 12 urgent incidents means about 100 reports at minimum. If the user stops at about 70, the validator fails. The minimums would have to be lowered by an explicit decision (Question 6 of the spec, already answered: about 100).

## Questions for the lead

1. **Urgent-in-top-10 on the test split can't reach 10.** With about 12–16 urgent incidents split 60/40, the test split holds about 5–6, and the spec scores "k of 10". The plan:
   - scores k / min(10, urgent incidents in the split, open incidents);
   - adds "≥ 5 urgent per split" to the validator;
   - also prints "k of 10".

   **Options:**
   - (a) Keep that as is.
   - (b) Ask the user for ≥ 20 urgent incidents, so the test split has about 8–10.
   - (c) Headline top-10 on `all`, since the ranking rules aren't fitted to dev; only merge thresholds and the D11 decision are.

   The plan prefers (a) plus (c) reported side by side. Which do you want?
2. **The spec's "0 duplicates" wording** ("no more than one `create` or `merge` event adding it") is broken by legitimate absorption merges. The plan counts placement events by `evidence.report_id`. Is that acceptable, or should the spec text change?
3. **`REPLAY_CACHE_MISS` becomes job-ending** (task 5 edits Feature 3's `JOB_ENDING_ERROR_CODES`). This follows R5's wording. Please confirm, since it changes a Feature 3 file.
4. **The storm pool is cut,** and the storm reuses dataset content. This saves a day of quota. Confirm?
5. **Commands as `python -m app.evals` and `make`,** not `uv run evals`. Confirm, or approve `package = true` with `[project.scripts]`.
6. **The hosted "Replay storm" button**, with its start, cancel and progress endpoints, and **"Reset demo data"** (the spec's live-map Design Gate section) aren't in week-3 phases 2–3. The plan leaves them to week 4 with Feature 11, reusing `app/storm/generate.py`. Confirm the owner.
7. **If the D11 cap helps on dev,** adopting it means a rules change: a `single_report_cap` key in `rules.yaml`, plus a scoring change and its tests. Who owns that, Feature 6 in week 4? This plan only measures it.
8. **No-damage photos (D9).** Tuning `EXTRACTION_MIN_CONFIDENCE` properly needs a few reports whose truth is "no damage", like the deer photo. The label schema requires one of the four types. Should the dataset allow `label.damage_type: null` for 3–5 such reports? It would be counted correct only when the report ends up unclassified. That is a small spec change; the plan leaves it out unless you say yes.
9. **The intake passcode half of task 10** stays with Feature 11. Fine?
