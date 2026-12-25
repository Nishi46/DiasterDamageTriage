# Plan: ship

> **D14 (2026-12-24): only phases 1 (CI), 4 (README) and 5 (demo script) are built in week 4.** Phases 2 (production hardening), 3 (Render and Supabase) and 3b (replay and reset buttons), and user steps U1–U8 that serve hosting, are deferred: the plan stays as written for a later hosted demo. The demo video is recorded on the laptop.

**Spec**: .planning/specs/ship.md (with every "Carried over from … security review" section)
**Epic**: disaster-damage-triage (Feature 11)
**Order file**: [week-4](week-4.md) (D13): Features 7, then 8, then 11. Phase 1 (CI) can start alongside Feature 7.
**Created**: 2026-12-24
**Status**: draft
**Mode**: CI, backend hardening, packaging and docs, plus a small amount of frontend (the passcode gate, the health page, and the replay buttons if they're built)

> **Lead decisions (2026-12-24).** These win over anything below that still reads differently:
> - **Q1, yes:** the replay button (phase 3b) goes last and is cut first.
> - **Q2, yes:** "reset" means closing simulator-only incidents through Feature 7's close.
> - **Q3:** no startup refusal of `MERGE_ALLOW_INCIDENT_MERGE` and no new Feature 5 work. The hosted demo runs with the **same merge settings as the committed baseline** (`baseline.json` → `run.thresholds`, plus the default `MERGE_ALLOW_INCIDENT_MERGE=true`). The week-2 "joining incidents" finding is an accepted risk for the demo, written in `docs/deploy.md` and README Limitations. A dispatcher can undo a bad join.
> - **Q4:** 25 reports per IP per day on the hosted demo.
> - **Q5, yes:** the user commits an `all`-split run beside the baseline (step U9). The README's urgent row shows both.
> - **Q6: migrate from the laptop.** Render holds only the limited `triage_app` role. Startup refuses to start unless the database is at the Alembic head (task 2.21), and the hosted guard refuses an owner credential in Render's environment. Migrating Supabase is user step U4a, repeated before any migration merges to `main`.
> - **Correction:** Feature 7 owns migration 0008 (a `closed_reason` check) and Feature 8 owns 0009. Feature 8's Gemini calls count against the shared budget through a reserve of 20 calls.

## Reconciled with the code and contracts

The spec, `_shared-contracts.md` and the code on `main` disagree in these places. Where they differ, this plan follows the contracts and the code:

| # | Spec says | This plan does | Why |
|---|---|---|---|
| 1 | `EXTRACTOR=replay` / `live` | `EXTRACTION_MODE` | R5 |
| 2 | `PHOTO_STORE`, `SUPABASE_SERVICE_ROLE_KEY` | `MEDIA_STORE`, `SUPABASE_SERVICE_KEY`, `SUPABASE_BUCKET` | R9; these settings already exist in `app/config.py` |
| 3 | `GEMINI_DAILY_CALL_BUDGET`, with a new deferral and banner | `GEMINI_DAILY_REQUEST_BUDGET` (default 200), which already exists, along with the deferral (`app/extraction/budget.py`), `system_flags` and `PausedBanner` (R7, R12). **Nothing new is built** | Features 3 and 4 already built them |
| 4 | `QUEUE_BACKEND=postgres` | No setting | The Kafka adapter was cut (D12), so Postgres is the only queue |
| 5 | Signed URLs with `PHOTO_URL_TTL_S` for the dispatcher UI | Photos go through Feature 7's authenticated `GET /api/v1/report/photo`, which calls `MediaStore.get`. `SupabaseMediaStore.get_url` returns a signed URL (`MEDIA_SIGNED_URL_TTL_S`, default 600) only to complete the protocol; nothing in the UI uses it | The approved Feature 7 spec and design proxy photos so local and Supabase storage behave the same. The bucket stays private either way |
| 6 | `storm run --reports 500 --mode replay --speed 50` | `python -m app.storm run --reports 500 --duration 10m --speed 50 --resubmit-rate 0.05` (no chaos) | R14: the commands run as `python -m app.storm`. The storm has no `--mode` because it is always replay. `uv run storm` doesn't exist (`package = false`) |
| 7 | `npm test -- --run`, plus a separate `tsc --noEmit` | `npm test` (already `vitest run`) and `npm run build` (already `tsc -b && vite build`) | Running the same checks twice wastes CI minutes |
| 8 | `pytest -m "not eval"` in `backend`; `pytest -m eval` in `evals` | `backend` runs plain `uv run pytest`: `addopts` already excludes `eval` and `storm`. `evals` runs `-m "eval or storm"`, the same as `make test-evals` | Feature 9's markers |
| 9 | The CI evals job always runs the 500-report storm | The storm step runs only when `evals/dataset/reports.jsonl` **and** a recorded `evals/cache/extractions-*.jsonl` exist. Until then it is skipped with a `::notice::`. The baseline gate already skips with a reason while `baseline.json` is missing | The user's labelling and recording run alongside this work (week-4). CI must stay green before they finish. Once `baseline.json` is committed, a missing or stale cache makes the gate **fail** (edge case 4), not skip |
| 10 | The public `/health` returns extensions and queue counts | Public `GET /api/v1/health` returns `{status}` after a `SELECT 1`. The full report moves to the dispatcher-only `GET /api/v1/health/details` | Feature 1 security carry-over |
| 11 | `wake.sh` prints the database and queue status | `wake.sh` prints the status and how long the wake took. The details are on `/health` after sign-in | Same reason as row 10 |
| 12 | The frontend shows "Waking up the demo…" when the first health check takes over 3 s | No change. The approved designs already cover this: report-intake screen L (slow after 8 s, built in `AppConfigProvider`) and live-map login "server waking" (5 s) | The approved designs bind the frontend |
| 13 | The storm reset soft-deletes simulator reports | The reset **closes** every open incident whose active reports all come from the simulator. It goes through Feature 7's close operation with reason `invalid` and the note "Demo reset", and writes `status_change` events. Reports are never touched | CLAUDE.md: `reports` never change after insert, and every change is an event |
| 14 | The hosted replay button calls the storm CLI's machinery | The button runs in-process: `generate.py` makes the plan, and `IntakeManager.submit` is called with simulator rights. With `SIMULATOR_REPLAY_ONLY=true`, a `source=simulator` report always takes the replay path, even while the worker is live. A cache miss is `REPLAY_CACHE_MISS`, and **no model is called** | The hosted worker runs `EXTRACTION_MODE=live` for residents. Without this rule, storm reports would spend the 200-call Gemini budget |
| 15 | `VOICE_ENABLED=false` "because 512 MB" | Voice stays off, because voice was cut entirely (D12). The video uses the text fallback | D12 |
| 16 | Migrations run at container startup as the owner | **Migrations run from the laptop** (U4a) with `MIGRATION_DATABASE_URL`, the owner URL, which only `migrations/env.py` reads. Render holds only `DATABASE_URL` for the least-privilege `triage_app` role. Hosted startup checks that the database is at the Alembic head and refuses to start otherwise (task 2.21) | Feature 1 security carry-over; lead decision Q6. A deploy whose migration hasn't been applied fails its health check, so Render keeps the previous version live |
| 17 | The passcode gate (D5, R11) isn't mentioned | Built here: the backend half of `get_intake_access`, `GET /api/v1/intake/check`, `PasscodeGate`, and the `ReportPage` wiring (intake tasks 10, 22, 43, 54 and 57, all deferred to Feature 11) | D5 makes it required on the hosted demo, and `app/api/intake_access.py` says Feature 11 owns it |
| 18 | `SupabaseMediaStore` exists (Feature 2) | Built here. Both `get_media_store` and `build_media_store` raise `NotImplementedError` today | Intake task 24 was deferred to Feature 11 |
| 19 | The `simulated_received_at` bound "within a year" | Enforced **only when `DEPLOY_ENV=hosted`** | The eval harness uses a fixed 2026 base date. A bound that is always on would break CI evals after 2027 |

## What already exists, and what this plan builds

| Need | State on `main` | In this plan |
|---|---|---|
| Lint, tests and evals as `make` targets | `make lint`, `make test`, `make test-evals`, `make storm`, `evals-*` | CI calls the same commands |
| The baseline gate that skips when inputs are missing | `tests/evals/test_eval_baseline.py` (`_missing_inputs`) | used as is |
| Storm tests on a fixture dataset (`storm` marker, real subprocesses) | `tests/storm/test_storm_e2e.py`, `test_storm_chaos.py`, `test_processes.py` | run in CI's `evals` job |
| `pytest-socket` (only localhost) | `pyproject.toml` addopts | CI also adds a dead proxy (task 1.3) for the storm's child processes |
| The Gemini budget deferral and paused banner | built (Features 3 and 4) | documented only |
| Docker image | `backend/Dockerfile`, one stage, API only; compose builds it from `./backend` | made multi-stage with the root as build context (task 3.6) |
| `MediaStore` protocol, `LocalMediaStore` | built | `SupabaseMediaStore` (task 3.1) |
| `Worker` that doesn't need the main thread | `app/worker/main.py` | run in the API's lifespan (task 3.4) |
| `RateLimiter` with per-minute buckets only | `app/rate_limit.py` | per-day buckets (task 2.8) |
| The client IP as `request.client.host` | `routers/auth.py:59`, `routers/reports.py:134` | one helper (tasks 2.5 and 2.6) |
| `evals report` | **doesn't exist** | tasks 4.1 and 4.2 |
| `evals/cache/`, `evals/results/`, `reports.jsonl` | **not yet committed** (only `evals/dataset/README.md`) | CI tolerates their absence (row 9) |
| `.github/`, `scripts/`, `docs/` | don't exist | created here |

**No migration.** Feature 11 adds no table or column (Feature 7 takes 0008, Feature 8 takes 0009). The least-privilege role is a one-time SQL script, not a migration, because roles are cluster-wide and the password is the user's.

---

## Architecture

### Hosted topology

```
phone / laptop ──HTTPS──> Render free web service (one container, 512 MB)
                            uvicorn (1 process)
                              ├─ FastAPI /api/v1/*         (security headers, docs off)
                              ├─ SPA files from STATIC_DIR (frontend/dist, index fallback)
                              ├─ StreamHub (SSE)
                              └─ Worker thread (WORKER_CONCURRENCY=1), own engine with lock_timeout
                            startup: uvicorn; the lifespan refuses unless alembic_version = head
                            (migrations run from the laptop as the owner: U4a)
                                  │                                   │
                     Session pooler :5432 (IPv4)              Storage REST (httpx)
                                  ▼                                   ▼
                       Supabase Postgres (role triage_app)    private bucket report-photos
                                  ▲
GitHub Actions keepalive.yml (every 3 days) ──GET /api/v1/health──┘ (SELECT 1 wakes the database too)
```

### Components

| Component | Location | Kind | Notes |
|---|---|---|---|
| CI workflow | `.github/workflows/ci.yml` | new | `backend`, `frontend`, `evals` jobs; `permissions: contents: read`; no `secrets.*` anywhere |
| Keep-alive | `.github/workflows/keepalive.yml` | new | `cron: "17 12 */3 * *"` plus `workflow_dispatch`; curl with retries over the cold start; uses only `secrets.DEMO_URL` |
| Dependabot | `.github/dependabot.yml` | new | `uv` (`/backend`), `npm` (`/frontend`), `docker` (`/backend`, `/db`), `github-actions` (`/`); weekly |
| Hosted settings | `app/config.py` | changed | `deploy_env` (`local` \| `hosted`; `hosted` when the `RENDER` env var is present), `migration_database_url` (laptop only), `trusted_proxy_hops` (0), `intake_daily_limit_per_ip` (50; 25 on the hosted demo), `intake_max_concurrent_uploads` (4), `worker_lock_timeout_ms` (0 = off), `run_worker_in_process` (false), `static_dir` (None), `db_pool_size` (5), `db_max_overflow` (5), `simulated_received_at_max_skew_days` (365), `simulator_replay_only` (false), `media_signed_url_ttl_s` (600) |
| Hosted guard | `app/config.py` → `check_hosted_settings(settings)` | new function | raises `HostedSettingsError` listing **every** problem, not only the first |
| Secret masking | `app/logging_setup.py` | new | `SecretMaskFilter` replaces every `SecretStr` value and the password in any database URL with `***`; `configure_logging(settings)` installs it on the root and uvicorn loggers |
| Client IP | `app/api/client_ip.py` | new | `client_ip(request, trusted_hops) -> str`: the right-most untrusted `X-Forwarded-For` hop, or the peer when hops = 0 |
| Security headers | `app/api/security_headers.py` | new | pure ASGI middleware (it must not buffer SSE) |
| SPA files | `app/api/spa.py` | new | `SpaStaticFiles`: index fallback for client routes, `immutable` caching for `/assets/*`, `no-cache` for `index.html`, never answers under `/api/` |
| In-process worker | `app/worker/in_process.py` | new | `InProcessWorker.start()` / `stop(timeout)` around `Worker.run()` on a daemon thread |
| Supabase store | `app/media/supabase.py` | new | Storage REST over one shared `httpx.Client` (10 s timeout) |
| Passcode | `app/api/intake_access.py`, `routers/reports.py` | changed | R11 |
| Upload slots | `routers/reports.py` | changed | an `asyncio.Semaphore(intake_max_concurrent_uploads)` on `app.state`. When it is full: `503 SERVER_BUSY` with `Retry-After: 5`, before the body is read |
| Least-privilege role | `deploy/supabase/app_role.sql` | new | `CREATE ROLE triage_app LOGIN PASSWORD '<CHANGE_ME>'`; `USAGE` on `public` (and `extensions` if present); `SELECT, INSERT, UPDATE, DELETE` on all tables and views; `USAGE, SELECT` on sequences; `ALTER DEFAULT PRIVILEGES` for the running owner; `ALTER ROLE … SET search_path = public, extensions`. No `CREATE`, no `TRUNCATE`, no ownership |
| README table | `app/evals/readme.py` | new, pure | `render_results(baseline, storm, *, links) -> str`, `replace_between_markers(text, block) -> str` |
| Hosted replay (cut first) | `app/managers/storm_replay_manager.py`, `app/api/routers/storm.py` | new | phase 3b |
| Docs | `docs/deploy.md`, `docs/demo-script.md`, `README.md`, `render.yaml`, `scripts/wake.sh` | new or rewritten | |

### CI design (phase 1)

```yaml
on:
  push:                # every branch, so a push to a branch runs CI (spec testing criteria)
  pull_request:        # forks; same-repo PRs are skipped below to avoid double runs
  workflow_dispatch:
concurrency: { group: ci-${{ github.ref }}, cancel-in-progress: true }
permissions: { contents: read }
```

Every job has `if: github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name != github.repository` and `timeout-minutes: 15`. Every action is pinned to a full commit SHA, with the tag in a comment. Dependabot bumps them.

| Job | Steps |
|---|---|
| `backend` | checkout → `docker/setup-buildx-action` → `docker/build-push-action` building `db/` with `tags: triage-db:local`, `load: true`, `cache-from/to: type=gha,scope=db` → `docker compose up -d --no-build --wait db` → `astral-sh/setup-uv` (cache on, keyed on `backend/uv.lock`) → `uv sync --frozen` → `uv run ruff check .` → `uv run ruff format --check .` → `uv run mypy app tests` → `uv run pytest` |
| `frontend` | checkout → `actions/setup-node` (Node 22, npm cache on `frontend/package-lock.json`) → `npm ci` → `npm run lint` → `npm test` → `npm run build` |
| `evals` (`needs: backend`) | the same db and uv steps → job env `EXTRACTION_MODE=replay`, `GEMINI_API_KEY: ""`, `HTTP_PROXY`/`HTTPS_PROXY=http://127.0.0.1:9`, `NO_PROXY=localhost,127.0.0.1,::1` → step "model hosts unreachable": `curl -sS --max-time 5 https://generativelanguage.googleapis.com` must fail → `uv run pytest -m "eval or storm"` → step `inputs` sets `recorded=true` only when `evals/dataset/reports.jsonl` and `evals/cache/extractions-*.jsonl` exist → if recorded: the 500-report storm (row 6), else `echo "::notice::No recorded dataset yet: storm replay not measured"` → `uv run python -m app.evals report --readme --check` (after phase 4) → `actions/upload-artifact` (`if: always()`, `evals/results/*.json`, `evals/runs/**/*.log`, `if-no-files-found: ignore`, 7-day retention) |

**The model-call guard has three layers:**
1. `pytest-socket` covers every in-process test.
2. The dead proxy covers the storm's api and worker children, because `httpx` and `google-genai` both honour `HTTPS_PROXY`.
3. `GEMINI_API_KEY` is empty, and replay mode builds `ReplayOnlyVisionModel` and `ReplayOnlyEmbedder`, which raise if they are called.

On failure, the eval step prints: "A REPLAY_CACHE_MISS means the prompt or dataset changed: run `make evals-record` locally and commit `evals/cache/`."

The workflow pins the `db` image name, so `docker-compose.yml` gains `image: triage-db:local` on the `db` service. A new lint step checks for secrets: `! grep -nE 'secrets\.' .github/workflows/ci.yml`.

### Hosted startup order (`create_app`, phase 2 and 3)

1. `configure_logging(settings)` (masking).
2. `check_hosted_settings(settings)` when `deploy_env` is `hosted`. It raises with every problem listed, so the container exits, Render's health check fails, and the previous deploy stays live (edge case 5).
3. `load_rules` (unchanged).
4. FastAPI is built with `docs_url=None, redoc_url=None, openapi_url=None` when hosted.
5. The security-headers middleware.
6. Routers.
7. The `/media` mount (local only, unchanged).
8. The SPA mount, last of all.
9. The lifespan first runs `check_schema_at_head` when hosted (task 2.21), then starts the stream hub and, when `run_worker_in_process` is set, `check_worker_settings` and then `InProcessWorker`.

**`check_hosted_settings` refuses:**
- `DATABASE_URL` left at the development default, with the `triage:triage` credentials, or with a user named `postgres` or `postgres.<ref>` (the owner; Render gets only `triage_app`);
- `MIGRATION_DATABASE_URL` set at all (the owner credential never goes to Render, Q6);
- `MEDIA_STORE=local` (edge case 7: "Render's disk is wiped on every restart; set MEDIA_STORE=supabase");
- `DISPATCHER_PASSWORD` or `SESSION_SECRET` unset, equal to a value in `KNOWN_DEV_SECRETS`, or a password shorter than 12 characters;
- `COOKIE_SECURE=false`;
- `INTAKE_PASSCODE` unset (D5);
- `TRUSTED_PROXY_HOPS=0`;
- `RUN_WORKER_IN_PROCESS=true` with `WORKER_CONCURRENCY` > 1;
- `EXTRACTION_MODE=replay` (the hosted demo extracts live; only simulator reports replay).

**The CSP:**
```
default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';
img-src 'self' data: blob:; worker-src 'self' blob:; connect-src 'self' https://tiles.openfreemap.org;
font-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'
```
The other headers are `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: same-origin`. When hosted, `Strict-Transport-Security: max-age=15552000` is added. MapLibre needs `blob:` workers and inline style attributes. Task 3.7 checks the map, photo previews and fonts in a real browser against this policy, and adjusts it only where a violation is logged.

---

## User steps (your accounts and hands)

**I never push, deploy or create accounts.** These steps are yours. Use free tiers only, and **never add a payment method anywhere.** If a provider asks for one, stop and tell me.

**U1. GitHub: first CI run** (after phase 1)
1. Push the branch: `git push -u origin <branch>`.
2. Open the repository on github.com → **Actions**. If asked, click **I understand my workflows, go ahead and enable them**.
3. Open the run for your push. Confirm that `backend`, `frontend` and `evals` are all green, and note the total time (target: under 10 minutes).
4. Click into `evals` → "Run storm replay". It should say "not measured" until your dataset and cache are committed.
5. Open **Settings → Secrets and variables → Actions** and confirm it's empty. CI needs no secrets.

**U2. Google AI Studio key** (before U4)
1. Go to https://aistudio.google.com/apikey and sign in.
2. Click **Create API key**. Choose **Create API key in new project** (a fresh project has billing off).
3. Open https://console.cloud.google.com/billing/projects and find that project. "Billing account" must say **Billing is disabled**. If it shows an account, choose **Disable billing**.
4. On AI Studio's rate-limit page, note the daily request limit for `gemini-3.5-flash-lite`. Set `GEMINI_DAILY_REQUEST_BUDGET` in U4 to at most 80% of it (200 is the current default).
5. Keep the key for U4. Don't use your local key: a separate key can be revoked without breaking your laptop stack.

**U3. Supabase project** (before U4)
1. Go to https://supabase.com/dashboard → **New project**. Organization: your personal free one. Name: `triage-demo`. Region: **West US (North California)**. Generate a strong database password and keep it.
2. Wait for "Project is ready" (about 2 minutes).
3. **Storage → New bucket**: name `report-photos`, **Public bucket off**, then **Create**.
4. **Project Settings → API keys**: copy the project URL and the **secret** key (`sb_secret_…`). If the smoke test in U5 gets a 401 from Storage, use the legacy `service_role` key from the same page instead.
5. **Connect** (top bar) → **Session pooler**: copy the URI. It looks like `postgresql://postgres.<ref>:[YOUR-PASSWORD]@aws-0-us-west-1.pooler.supabase.com:5432/postgres`. Change `postgresql://` to `postgresql+psycopg://` and put in your password. This is `MIGRATION_DATABASE_URL`. It stays on your laptop (U4a) and **never** goes into Render.
6. **SQL Editor → New query**: paste `deploy/supabase/app_role.sql`, replace `<CHANGE_ME>` with a new random password (`python -c "import secrets; print(secrets.token_urlsafe(24))"`), and click **Run**. "Success. No rows returned" is expected.
7. Build `DATABASE_URL` from step 5's URI: change the user to `triage_app.<ref>` and the password to step 6's password.
8. **Don't** enable the extensions from the Database → Extensions page. U4a's first migration creates `postgis`, `vector` and `uuid-ossp` itself. Run step 6 **after** U4a, so the role's grants cover every table. The script's default privileges also cover tables that later migrations create.

**U4a. Migrate Supabase from your laptop** (before the first deploy, and again before merging any branch that adds a migration)
1. On your laptop, check out the commit you're about to deploy (usually `main` after the merge, or the branch just before you merge it).
2. Run:
   ```sh
   cd backend
   MIGRATION_DATABASE_URL='postgresql+psycopg://postgres.<ref>:<db-password>@aws-0-us-west-1.pooler.supabase.com:5432/postgres' \
     uv run alembic upgrade head
   ```
   Put the URL in quotes and don't save it in `.env`. A shell history entry is the only trace, so clear it with `history -d` if you like.
3. The output ends with `Running upgrade … -> 0009` (or the newest number). Run `uv run alembic current` with the same variable: it must print `(head)`.
4. Only then merge or deploy. If you deploy first, the new version refuses to start ("database is at 000N, the code needs 000M: run U4a") and Render keeps the previous version live.
5. Migrations must stay backwards compatible for one deploy: the old version keeps running against the migrated database until the new one passes its health check. Every migration so far only adds things.

**U4. Render web service** (after phases 2 and 3 are on `main`, and after U4a)
1. Go to https://dashboard.render.com and sign up with GitHub. No card is needed for the free instance type.
2. Click **New → Blueprint**, pick this repository, and confirm `render.yaml`. Or click **New → Web Service** with: Language **Docker**, Branch `main`, Region **Oregon (US West)**, Dockerfile Path `backend/Dockerfile`, Docker Build Context Directory `.`, Instance Type **Free**, Health Check Path `/api/v1/health`.
3. Under **Environment**, add every variable in the `docs/deploy.md` table. Generate the secrets with `python -c "import secrets; print(secrets.token_urlsafe(32))"`:
   - `SESSION_SECRET`, `DISPATCHER_PASSWORD` (12+ characters), `INTAKE_PASSCODE`;
   - `DEPLOY_ENV=hosted`, `TRUSTED_PROXY_HOPS=1` (corrected in U5).
4. Click **Create Web Service** (or **Apply**). The first build takes about 5–8 minutes. In the logs, watch for `Database schema at head (000N)` and then `Uvicorn running`. **Don't** add `MIGRATION_DATABASE_URL`: the hosted guard refuses to start with it.
5. Copy the `https://<name>.onrender.com` address.

**U5. Verify the hosted demo**
1. On your laptop, run `scripts/wake.sh https://<name>.onrender.com`. It must print `healthy after …s` and exit 0.
2. On your phone, using **mobile data** (not Wi-Fi), open `https://<name>.onrender.com/dispatch` and sign in.
3. Open `https://<name>.onrender.com/health`. Under "Client", compare **chosen** with your phone's public IP (search "what is my ip" on the phone). If they differ, count the right-most entries in **forwarded for** that belong to Render. Set `TRUSTED_PROXY_HOPS` to that count in Render's Environment, save (Render redeploys), and check again.
4. On the phone, open `/report`, enter the demo code, take a photo, and send. Within a minute the pin appears on `/dispatch`, and the photo loads on the incident page.
5. In Supabase **Storage → report-photos**, confirm the photo is listed and the bucket is still **private**.
6. Tell me the results of steps 1–5, plus any CSP warnings in the browser console (desktop Chrome → DevTools → Console).

**U6. Keep-alive**
1. On GitHub: **Settings → Secrets and variables → Actions → New repository secret**. Name `DEMO_URL`, value `https://<name>.onrender.com`.
2. **Actions → keepalive → Run workflow**. It must go green.
3. GitHub turns off scheduled workflows after 60 days with no repository activity. If the demo needs to live longer, re-enable it from the same page.

**U7. Before any live demo** (also in `docs/deploy.md`)
1. In the Supabase dashboard, check the project isn't **Paused**. If it is, click **Restore project** and wait for it.
2. About 5 minutes before the demo, run `scripts/wake.sh https://<name>.onrender.com`.
3. If extraction is paused (the banner is showing), use the storm replay or the video.

**U8. Record the demo video** (phase 5; laptop stack plus a phone through a tunnel). Follow `docs/demo-script.md`. Upload it as an **unlisted** YouTube video, or as a GitHub release asset, and send me the link for the README.

---

## Tasks

Write the test first in every task. Paths are from the repo root. No task touches more than 3 files, and each task is one commit. "Agent check" means a step I run locally, not a user step.

### Phase 1: CI (independent of Features 7 and 8)

| # | Task | Files | Test |
|---|---|---|---|
| 1.1 | Give the `db` service a fixed image name (`image: triage-db:local`) so CI can load a cached build. Add the `backend` and `frontend` jobs as designed above | `docker-compose.yml`, `.github/workflows/ci.yml` | Agent check: `docker compose config` shows the image; `make up` and `make down` still work; `actionlint` (the `rhysd/actionlint` Docker image) passes; each job's commands, run in a fresh `git worktree`, pass |
| 1.2 | The `evals` job: dead-proxy env, the unreachable-hosts step, `pytest -m "eval or storm"`, the `inputs` step, the conditional storm, artifacts, the failure hint, and the secrets grep | `.github/workflows/ci.yml` | `actionlint` passes. Agent check: with `HTTPS_PROXY=http://127.0.0.1:9`, the curl step fails as intended and `make test-evals` still passes locally (the storm children reach only loopback). Delete a fixture line, and the storm test fails as it should |
| 1.3 | Pin the base images to digests (`python:3.12-slim`, `ghcr.io/astral-sh/uv:0.12`, `postgres:16`; resolve with `docker buildx imagetools inspect`). Pin every action to a commit SHA (resolve with `git ls-remote`). Add Dependabot for uv, npm, docker and github-actions | `backend/Dockerfile`, `db/Dockerfile`, `.github/dependabot.yml` | `docker compose build` succeeds. `make test` passes against the rebuilt db. A YAML schema check passes on `dependabot.yml` (via the actionlint image's `yq`, or by hand) |
| 1.4 | **(Checkpoint, agent)** Time each job's commands locally: `make lint`, `uv run pytest`, `make test-evals`, frontend `npm ci && npm test && npm run build`. If `make test-evals` takes over 5 minutes, CI deselects `tests/storm/test_storm_chaos.py`'s repeats beyond the first (`-k "repeat1 or not chaos"`). Record the timings in the commit message | none (or `ci.yml` if deselecting) | the projected critical path, `backend` + `evals`, is under 9 minutes |
| U1 | **User:** the first CI run (see U1) | none | all three jobs green, under 10 minutes |

### Phase 2: production hardening (security carry-overs; before any hosted deploy)

| # | Task | Files | Test |
|---|---|---|---|
| 2.0 | Add every new setting from the Components table, with defaults and validation (`trusted_proxy_hops ≥ 0`, `worker_lock_timeout_ms ≥ 0`, `static_dir` must be a directory when set). `deploy_env` defaults to `hosted` when `RENDER` is in the environment | `backend/app/config.py`, `backend/tests/test_config_hosted.py` | The defaults; env overrides; `RENDER=true` gives `hosted`; an explicit `DEPLOY_ENV=local` beats `RENDER`; `static_dir` pointing at a missing folder fails; none of the new settings appear in `/config`'s output |
| 2.1 | `check_hosted_settings` and `HostedSettingsError` with the rules above, and `KNOWN_DEV_SECRETS`. `.env.example` drops its working `DISPATCHER_PASSWORD` and `SESSION_SECRET` (blank, with a "generate with …" comment) and documents the new settings | `backend/app/config.py`, `backend/tests/test_hosted_settings.py`, `.env.example` | One failing case per rule, each naming its setting. A valid hosted set passes. Several problems are reported together. A test parses `.env.example` and fails if any non-empty secret-named value isn't in `KNOWN_DEV_SECRETS`. Local mode runs no checks |
| 2.2 | `app/logging_setup.py`: `SecretMaskFilter(settings)` and `configure_logging(settings)` | `backend/app/logging_setup.py`, `backend/tests/test_secret_masking.py` | A log record whose message or args contain the Gemini key, the session secret, the passcode or a database URL password comes out with `***`. A walk over `Settings.model_fields` asserts that every field whose name contains `KEY`, `SECRET`, `PASSWORD`, `TOKEN` or `PASSCODE` is a `SecretStr` (edge case 8) |
| 2.3 | Wire the startup: `create_app` calls `configure_logging`, then `check_hosted_settings` when hosted, and turns the docs off when hosted. `worker/main.py` does the same before `check_worker_settings` | `backend/app/main.py`, `backend/app/worker/main.py`, `backend/tests/test_hosted_startup.py` | `create_app` with a hosted, local-media setting raises `HostedSettingsError` naming `MEDIA_STORE`. A valid hosted app returns 404 for `/docs`, `/redoc` and `/openapi.json`, which a local app still serves. The worker's `main()` exits 2 on a bad hosted setting |
| 2.4 | `HealthManager.liveness()`: a `ping()` only, returning `OK` or `DEGRADED` (no extensions, no `GROUP BY`) | `backend/app/managers/health_manager.py`, `backend/tests/test_health_manager.py` | A reachable fake → `OK` with 0 queue-stat calls. A `ping` raising `SQLAlchemyError` → `DEGRADED`. `check()` is unchanged |
| 2.5 | Split health: public `GET /health` → `HealthStatusResponse {status}` (200 or 503); `GET /health/details` → the current `HealthResponse` behind `DispatcherDep`. Add `/health/details` to `KNOWN_GUARDED` | `backend/app/api/routers/health.py`, `backend/app/api/schemas/health.py`, `backend/tests/test_health_api.py` | Public: exactly the key `status`; 503 when the database is unreachable (edge case 2); no extension names in the body. Details: 401 without a cookie, the full body with one. `test_dispatcher_auth_guard.py` passes (its list is updated in this commit if needed; that makes 4 files, so the guard edit can go with task 2.6) |
| 2.6 | `client_ip(request, trusted_hops)`: with 0 hops, the peer; with n hops, the n-th entry from the right of the comma-joined `X-Forwarded-For` values. If there are fewer entries than n + 1, the left-most, plus a one-time warning. Whitespace and empty entries are ignored, and it never raises | `backend/app/api/client_ip.py`, `backend/tests/test_client_ip.py`, `backend/tests/test_dispatcher_auth_guard.py` | A table of cases: no header; one hop with `"spoofed, real"` → `real`; two hops; garbage entries; two `X-Forwarded-For` headers; hops greater than the entries. The guard file gains `/health/details` (and later `/intake/check`, which is already listed) |
| 2.7 | Use `client_ip` in login and intake. The health details gain `client: {peer, forwarded_for, chosen}`, for U5 step 3 | `backend/app/api/routers/auth.py`, `backend/app/api/routers/reports.py`, `backend/app/api/routers/health.py` | (Tests in `tests/test_client_ip_routes.py`, which counts as this task's test file, with the health schema field added in the same commit if needed.) With `TRUSTED_PROXY_HOPS=1`, six logins from `X-Forwarded-For: a, 1.1.1.1` and one from `…, 2.2.2.2`: the sixth from 1.1.1.1 gets 429, and the one from 2.2.2.2 gets 401 (a wrong password, not rate-limited). With hops = 0, the header is ignored. Intake is keyed the same way |
| 2.8 | `RateLimiter` gains periods: `add_bucket(bucket, limit, period=Period.MINUTE)` with `RateLimitItemPerDay` for `Period.DAY`. The constructor accepts `{bucket: (limit, period)}` and plain ints, which still mean per minute | `backend/app/rate_limit.py`, `backend/tests/test_rate_limit.py` | A daily bucket of 3 refuses the 4th hit and reports a `retry_after_s` near 86 400. Minute buckets are unchanged (the existing tests pass) |
| 2.9 | The per-sender daily cap: `INTAKE_DAILY_BUCKET` (`intake_daily_limit_per_ip`) registered in `get_rate_limiter`. `IntakeManager._check_rate_limit` peeks the daily bucket, then hits the minute bucket, then hits the daily bucket. Simulator requests and repeat submissions skip both, as now | `backend/app/managers/intake_manager.py`, `backend/app/api/deps.py`, `backend/tests/test_intake_daily_cap.py` | With a daily limit of 3 and a minute limit of 10: the 4th new report from one IP → 429 `RATE_LIMITED` with `Retry-After`; another IP is unaffected; a repeat `client_submission_id` still returns 200; a simulator request is never capped (edge case 9) |
| 2.10 | Upload slots: the router acquires `request.app.state.upload_slots` (created on first use, sized from settings) **before** `limited.form(...)`. If no slot frees within 0.5 s → `503 SERVER_BUSY`, `Retry-After: 5`. The slot is always released, including on 413 and 422 | `backend/app/api/routers/reports.py`, `backend/app/domain/error_codes.py`, `backend/tests/test_intake_upload_slots.py` | With 1 slot held by a test, a second request gets 503 with the header, and the stub manager is never called. After release, the next request gets 201. A 413 releases its slot. The client's existing `submitWithRetry` retries 5xx, so a resident sees a short wait, not an error |
| 2.11 | Bound `simulated_received_at` when hosted: `IntakeManager` takes `received_at_max_skew: timedelta \| None`, which `get_intake_manager` passes only when `deploy_env` is `hosted`. Outside the bound → 422 `VALIDATION_ERROR` on `simulated_received_at` | `backend/app/managers/intake_manager.py`, `backend/app/api/deps.py`, `backend/tests/test_simulated_received_at_bound.py` | Hosted: now + 366 days → 422; now − 300 days → 201. Local: a 2020 date → 201 (the evals keep working). The eval harness tests pass unchanged |
| 2.12 | Lock waits and pool size: `make_engine(url, *, lock_timeout_ms=0, pool_size, max_overflow)`. `build_worker` builds its own engine with `-c lock_timeout=<ms>` when `worker_lock_timeout_ms` > 0, and its own session factory | `backend/app/db/session.py`, `backend/app/worker/wiring.py`, `backend/tests/test_worker_lock_timeout.py` | A test session holds the damage-type advisory lock. A worker with a 300 ms timeout processes a job for that type: the attempt fails with a lock timeout, the job goes back to `pending` with backoff, and it is **not** failed. Releasing the lock lets the retry succeed. `SHOW lock_timeout` on a worker session is `300ms`, and on an api session `0` |
| 2.13 | The security-headers middleware (pure ASGI; it adds headers on `http.response.start` only) and its registration in `create_app` | `backend/app/api/security_headers.py`, `backend/app/main.py`, `backend/tests/test_security_headers.py` | Every response, including 404s, the SSE stream and static files, carries the headers. HSTS appears only when hosted. An SSE response still streams its first event before the body ends (the middleware doesn't buffer) |
| 2.14 | Least-privilege role: `deploy/supabase/app_role.sql` (the `<CHANGE_ME>` placeholder, no hard-coded owner name). `migrations/env.py` prefers `migration_database_url` when set | `deploy/supabase/app_role.sql`, `backend/migrations/env.py`, `backend/tests/test_app_role.py` | On the test database: create the `triage_app_test` role from the script (with the placeholder substituted and the role renamed), connect as it, run intake plus one worker job end to end with fakes (insert, update, advisory lock, the view), then expect `CREATE TABLE`, `DROP TABLE reports`, `TRUNCATE reports` and `ALTER TABLE reports …` all to raise `InsufficientPrivilege`. The role can `SELECT version_num FROM alembic_version` (task 2.21 needs it) but can't update it. Drop the role in `finally`. Alembic with `MIGRATION_DATABASE_URL` set connects with that URL. `test_migration_imports.py` still passes |
| 2.15 | Passcode, backend half (intake task 10): with `INTAKE_PASSCODE` set, a missing or wrong `X-Intake-Passcode` raises `401 PASSCODE_INVALID` (`hmac.compare_digest`). A valid simulator token skips it. Update the module docstring | `backend/app/api/intake_access.py`, `backend/tests/test_intake_access.py`, `backend/tests/test_reports_api.py` | Unit: unset → allowed; set → right, wrong, missing and empty; a valid token skips it. API: 401 before the body is read (a 10 MiB body still gets 401 quickly, and the stub manager is never called) |
| 2.16 | `GET /api/v1/intake/check` (intake task 22): 204 or `401 PASSCODE_INVALID`, 204 when no passcode is set, rate-limited in its own `intake_check` bucket keyed by `client_ip` | `backend/app/api/routers/reports.py`, `backend/app/api/deps.py`, `backend/tests/test_intake_check_api.py` | 204, 401, and 204 when unset; past the bucket → 429; checks don't spend the intake bucket. The auth guard test's `PUBLIC_ROUTES` already lists the route |
| 2.17 | Frontend `api/intake.ts` (intake task 43): `checkPasscode(code)`; `savePasscode`, `loadPasscode` and `clearPasscode` in `sessionStorage`. `createReport` already sends the header | `frontend/src/api/intake.ts`, `frontend/src/api/intake.test.ts` | 204 → `valid`, 401 → `invalid`, other errors → `error`. The header is sent. Storage round-trips and clears |
| 2.18 | `PasscodeGate` (intake task 54; report-intake design screen 0): default, checking (`aria-busy`), wrong code (`aria-invalid`, `aria-describedby`, focus returns), the "No code?" line, and the changed-code variant | `frontend/src/routes/report/components/PasscodeGate.tsx`, `…/PasscodeGate.module.css`, `…/PasscodeGate.test.tsx` | Right code → `onAccepted` and the code saved; wrong → message, `aria-invalid` and focus; the variant's copy appears. Tokens only, so no raw colours |
| 2.19 | `ReportPage` wiring (intake task 57, gate part): show the gate when `passcodeRequired` and no code is stored; pass the code to `createReport`. A 401 while sending keeps the report in IndexedDB, opens the gate with the changed-code message, and returns to the filled form with **Send saved report** (no automatic send). `rejection.ts` drops its "until then" comment | `frontend/src/routes/report/ReportPage.tsx`, `frontend/src/routes/report/ReportPage.test.tsx`, `frontend/src/routes/report/state/rejection.ts` | The gate appears only when required. 401 → gate → the form with "Send saved report" and 0 extra requests. When `passcodeRequired` is false, the flow is unchanged (the existing tests pass) |
| 2.20 | The health page reads `/api/v1/health/details` and shows a "Sign in to see system details" link to `/dispatch/login` on 401. The new `client` block is rendered | `frontend/src/pages/HealthPage.tsx`, `frontend/src/pages/HealthPage.test.tsx`, `frontend/src/types/health.ts` | 200 → details including the client block; 401 → the sign-in link; 503 → details with the failing part named, as now |
| 2.21 | `check_schema_at_head(engine, script_location)`: reads `alembic_version` and compares it with `ScriptDirectory.from_config(...).get_heads()`, both read-only, so the `triage_app` role suffices. It raises `SchemaNotAtHead(current, head)` with the message "database is at {current}, the code needs {head}: run the migration step (docs/deploy.md, U4a)". The lifespan calls it when hosted, before anything else touches the database, and logs `Database schema at head ({head})` on success | `backend/app/db/schema_check.py`, `backend/app/main.py`, `backend/tests/test_schema_check.py` | On the test database at head → passes. After `alembic downgrade -1` on a scratch `_test` database → raises, naming both revisions. A missing `alembic_version` table → raises "never migrated". A hosted `TestClient` lifespan against a database one behind → startup fails. Local mode never runs the check |

### Phase 3: Render and Supabase

| # | Task | Files | Test |
|---|---|---|---|
| 3.1 | `SupabaseMediaStore(base_url, service_key, bucket, client, signed_url_ttl_s)`. `put` sends `POST /storage/v1/object/{bucket}/{key}` with `x-upsert: true`; `get` sends `GET` on the same path (404 → `MediaNotFound`); `delete` sends `DELETE` (404 is a no-op); `get_url` uses `POST /storage/v1/object/sign/{bucket}/{key}` with `expiresIn`. Headers are `apikey` and `Authorization: Bearer`. Keys go through `validate_key` | `backend/app/media/supabase.py`, `backend/tests/test_supabase_media_store.py` | `httpx.MockTransport`: paths, headers and the upsert header; a 4xx on `put` raises `MediaStoreError` with no key value in the message; a 404 on `get` → `MediaNotFound`; a 404 on `delete` → OK; the signed URL is absolute and carries the TTL; an invalid key raises before any request |
| 3.2 | Select it: `get_media_store` returns one cached instance per process (`lru_cache` on a builder keyed by settings identity, sharing one `httpx.Client`); `build_media_store` does the same for the worker | `backend/app/api/deps.py`, `backend/app/worker/wiring.py`, `backend/tests/test_media_store_selection.py` | `MEDIA_STORE=supabase` builds a `SupabaseMediaStore` in both places, and the same object across two requests; local is unchanged; the `NotImplementedError` paths are gone |
| 3.3 | `SpaStaticFiles` and the mount in `create_app` when `static_dir` is set, **after** every router (the comment says Features 7 and 8 include theirs above it) | `backend/app/api/spa.py`, `backend/app/main.py`, `backend/tests/test_spa.py` | A tmp `dist` with `index.html` and `assets/app.123.js`: `/`, `/report` and `/dispatch/incident?id=x` → index with `Cache-Control: no-cache`; `/assets/app.123.js` → `public, max-age=31536000, immutable`; `/assets/missing.js` → 404 (not index); `/api/v1/nope` → the JSON 404 error shape; `/api/v1/health` still works. With `static_dir` unset, nothing is mounted |
| 3.4 | `InProcessWorker`: `start()` builds the worker with `build_worker(settings)` and runs it on a daemon thread; `stop(timeout)` calls `worker.stop()` and joins. The lifespan starts it when `run_worker_in_process` is set and stops it before `hub.aclose()` | `backend/app/worker/in_process.py`, `backend/app/main.py`, `backend/tests/test_worker_in_process.py` | `TestClient` as a context manager with fake providers (`tests/extraction/fakes.py`): a report posted through intake is extracted and placed with no separate worker process; leaving the context stops the thread within `queue_lease_s`. A live setting with no key → startup fails with the `GEMINI_API_KEY` message. Off by default |
| 3.5 | **Agent check, then a commit:** `PHOTO_MAX_CONCURRENT_DECODES=1` and `MAX_PHOTO_PIXELS=24000000` go in `render.yaml` (task 3.8). Measure peak memory with the hosted image (task 3.6) under `docker run --memory=512m` with `WORKER_CONCURRENCY=1`: one 24 MP HEIF, one 24 MP PNG, then 10 normal phone JPEGs, with replay extraction. Record the peaks in `docs/deploy.md` | `docs/deploy.md` | Peak resident memory under 420 MB (82%). If it's over, lower `MAX_PHOTO_PIXELS` and record that |
| 3.6 | Multi-stage `backend/Dockerfile` with the root as context: a `frontend` stage (`node:22-slim` by digest, `npm ci`, `npm run build`); an `app` stage (today's image, with paths prefixed by `backend/`); and a final `hosted` stage (`app` plus `COPY --from=frontend /src/dist /app/static`, `ENV STATIC_DIR=/app/static`, and the CMD `sh -c 'exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port "${PORT:-8000}" --no-proxy-headers --timeout-graceful-shutdown 5'`; no `alembic upgrade` at startup, per Q6). Compose uses `build: {context: ., dockerfile: backend/Dockerfile, target: app}` for both api and worker. A root `.dockerignore` excludes `.git`, `.env*` (but not `.env.example`), `**/node_modules`, `backend/.venv`, `backend/media`, `evals/runs`, `.planning`, `.worktrees` and `frontend/dist` | `backend/Dockerfile`, `docker-compose.yml`, `.dockerignore` | Agent check: `docker build -f backend/Dockerfile .` (the default `hosted` target); run it against a scratch database (migrated beforehand with `alembic upgrade head`) with `DEPLOY_ENV=local` → `GET /` returns the app's HTML and `/api/v1/health` returns `{"status":"ok"}`. With `DEPLOY_ENV=hosted` settings against a database one migration behind, the container exits non-zero and never answers health (edge case 5, now meaning "deployed before U4a"). `make up` builds only the `app` target (the build log shows no frontend stage), and `make test` passes. `docker run … env` shows no `.env` was copied |
| 3.7 | **Agent check:** run the hosted image locally on `http://localhost` with `DEPLOY_ENV=local`, `STATIC_DIR` set and replay mode. In Chrome, exercise `/report` (photo preview), `/dispatch` (map tiles, SSE stream, list) and the incident page (photos), and read the console. Fix the CSP in `security_headers.py` only for violations seen | `backend/app/api/security_headers.py` (only if needed) | No CSP violations in the console. The map renders tiles, and SSE events arrive (the paused banner toggles with a seeded `system_flags` row) |
| 3.8 | `render.yaml` (one `type: web`, `runtime: docker`, `plan: free`, `region: oregon`, `dockerfilePath: ./backend/Dockerfile`, `dockerContext: .`, `healthCheckPath: /api/v1/health`, `autoDeploy: true`; every secret as `sync: false`; the fixed values inline: `DEPLOY_ENV`, `MEDIA_STORE`, `SUPABASE_BUCKET`, `EXTRACTION_MODE=live`, `RUN_WORKER_IN_PROCESS`, `WORKER_CONCURRENCY=1`, `VOICE_ENABLED=false`, `COOKIE_SECURE=true`, `PHOTO_MAX_CONCURRENT_DECODES=1`, `MAX_PHOTO_PIXELS=24000000`, `DB_POOL_SIZE=3`, `DB_MAX_OVERFLOW=2`, `WORKER_LOCK_TIMEOUT_MS=10000`, `INTAKE_DAILY_LIMIT_PER_IP=25`, `INTAKE_MAX_CONCURRENT_UPLOADS=2`, `SIMULATOR_REPLAY_ONLY=true`, the D1 town values; the merge settings are **not** set, so the code defaults apply, which must equal `baseline.json`'s `run.thresholds`). `docs/deploy.md`: the free-tier guardrails (no payment method; Gemini billing disabled; the budget and what happens when it runs out; the storm only in replay mode), the Supabase checklist (U3), the Render variable table, the pre-demo checklist (U7), the migration step (U4a) and its "backwards compatible for one deploy" rule, the troubleshooting list (paused project, "database is not at head", OOM restart and lease re-pickup, a 401 from Storage), and the memory numbers | `render.yaml`, `docs/deploy.md` | Agent check: every `render.yaml` key is in `Settings` (a one-off script compares them, and the result goes in the commit message); every hosted guard rule is satisfiable from `render.yaml` plus the U3/U4 secrets. Once `baseline.json` exists, the script also checks that the `Settings` defaults for `MERGE_MAX_DISTANCE_M`, `MERGE_MIN_SIMILARITY`, `MERGE_TIME_WINDOW_H` and `EXTRACTION_MIN_CONFIDENCE` equal its `run.thresholds` (Q3). If `evals tune` changed them, the defaults change in the same commit as the baseline |
| 3.9 | `scripts/wake.sh <url>`: polls `<url>/api/v1/health` every 5 s (`WAKE_TIMEOUT_S`, default 180); on 200, prints `healthy after Ns` and the body and exits 0; on timeout, exits 1 with the last status. `.github/workflows/keepalive.yml` runs `curl --fail --retry 12 --retry-delay 10 --retry-all-errors --max-time 30 "$DEMO_URL/api/v1/health"`, and a missing secret fails with a clear message | `scripts/wake.sh`, `.github/workflows/keepalive.yml` | Agent check: `shellcheck` is clean; against `make up`, exits 0; against a closed port with `WAKE_TIMEOUT_S=10`, exits 1 after about 10 s; `actionlint` passes on `keepalive.yml` |
| U2–U6 | **User:** the accounts, U4a's migration, the deploy and the verification above | none | U5 steps 1–5 pass. `TRUSTED_PROXY_HOPS` is confirmed |

### Phase 3b: hosted "Replay storm" and "Reset demo data" (D5, R14; **cut first**)

Needs Feature 7's close manager method, and its `ConfirmDialog` for the frontend.

| # | Task | Files | Test |
|---|---|---|---|
| B1 | Simulator reports replay only: the extraction state carries `report.source`. When `simulator_replay_only` is set and the source is `simulator`, `check_cache` takes the replay path (the database, then `ReplayCache`, then `REPLAY_CACHE_MISS`) even in live mode. `build_replay_cache` loads the cache when replay mode **or** the flag is on | `backend/app/managers/extraction_manager.py`, `backend/app/worker/wiring.py`, `backend/tests/test_simulator_replay_only.py` | Live mode with the flag: a simulator report with a cache line → succeeded, with 0 calls to the fake model and embedder; a simulator miss → `REPLAY_CACHE_MISS` on the first attempt and 0 calls; a resident report → the fake model is called. Flag off → unchanged. (If the report's source isn't on the loaded inputs yet, the repository read changes in this task too; split it if that makes 4 files) |
| B2 | `StormReplayManager.start(reports=100)`: loads the dataset and cache (`app/storm/runner.prepare_storm`), builds the plan with `generate.generate` (seeded by the run ID, a 60 s span, no resubmits), and submits on one background thread through an `IntakeManager` factory with `simulator=True`, `source=simulator`, IDs `sim:<run_id>:<n>` and `received_at` = now + offset. One run at a time: a second start → `ReplayRunning`. Returns `ReplayStarted(run_id, reports)` | `backend/app/managers/storm_replay_manager.py`, `backend/tests/test_storm_replay_manager.py` | The fixture dataset and cache (from `tests/evals/helpers.py` and `cache_helpers.py`) with an injected fast clock: 8 reports accepted with `source=simulator`; a second `start` while running raises; the plan is deterministic for a given run ID; no item without a cache line is used |
| B3 | `StormReplayManager.reset()`: finds open incidents whose active reports are all `source=simulator` (a new `StormReplayRepository.simulator_only_open_incidents()`), and closes each through Feature 7's close operation (reason `invalid`, note "Demo reset", actor "demo reset") with R1 locking and `expected_version`. A version conflict is retried once, then skipped and counted. Returns `ResetResult(closed, skipped)` | `backend/app/managers/storm_replay_manager.py`, `backend/app/repositories/storm_replay_repository.py`, `backend/tests/test_storm_replay_reset.py` | A mixed incident (simulator plus resident) stays open; simulator-only incidents close with a `status_change` event; `reports` rows are byte-identical before and after; a running replay → `ReplayRunning` |
| B4 | `POST /api/v1/storm/replay` → `{run_id, reports}` (409 `REPLAY_RUNNING`); `POST /api/v1/storm/reset` → `{closed, skipped}`; both behind `DispatcherDep`. Included in `create_app` above the SPA mount. The hosted stage of the Dockerfile copies `evals/dataset` and `evals/cache` and sets `EVALS_DIR` and `REPLAY_CACHE_DIR` | `backend/app/api/routers/storm.py`, `backend/app/main.py`, `backend/Dockerfile` | (Tests in `tests/test_storm_api.py`.) 401 without a cookie (the auth guard walk catches it); 200 shapes; 409 on a second replay. Agent check: the hosted image contains `/app/evals/cache/*.jsonl` |
| B5 | Frontend: `api/storm.ts` (`startReplay`, `resetDemo`), plus a "Replay storm" secondary button and a "Reset demo data" ghost button in the dispatcher header. Reset asks first through Feature 7's `ConfirmDialog` ("Close every incident made only of simulated reports? Resident reports aren't affected."). Toasts go to the existing `aria-live` region. Shown only when `GET /config` says `storm_replay_enabled` (added to `PublicConfig` in B4's commit if needed; otherwise it's derived from a 404) | `frontend/src/api/storm.ts`, `frontend/src/routes/dispatch/DispatchPage.tsx`, `frontend/src/routes/dispatch/DispatchPage.test.tsx` | The buttons are hidden when disabled; replay → a toast with the count; 409 → "A replay is already running"; reset → confirm → a toast "Closed N incidents"; cancel → no request |

### Phase 4: README

| # | Task | Files | Test |
|---|---|---|---|
| 4.1 | `app/evals/readme.py` (pure). `render_results(baseline: EvalResults \| None, storm: StormSummary \| None, *, links) -> str` renders one row per scope measure: merge precision and recall (test split), damage type accuracy, urgent incidents in the top 10 (test split, plus `all` when given), median location error (labelled exactly as `metrics.location_error` measures it), and lost reports in a 500-report replay. Each row shows numerator/denominator, the value, the dataset size, the date, the split and a link to its results file. A row with no measurement reads **"not measured"**, and the target never appears in the value column (it has its own "Target" column, labelled as a target). `StormSummary` is a small pydantic model reading only the fields it needs from a storm results file (`extra="ignore"`), so the module stays pure. `replace_between_markers` touches only the text between `<!-- results:start -->` and `<!-- results:end -->` and raises if the markers are missing or repeated. Add `app/evals/readme.py` to the purity guard | `backend/app/evals/readme.py`, `backend/tests/evals/test_readme.py`, `backend/tests/test_layer_imports.py` | A fixture baseline → each row's numbers equal the baseline's `num`/`den`/`value`, and the date equals `run.run_at`'s date. `None` baseline → every row reads "not measured", and no target string appears in a value cell. A storm file with 300 reports doesn't fill the 500-report row. Text outside the markers is byte-identical after a replace. Missing markers → an error naming them |
| 4.2 | `evals report --readme [--check] [--readme-path]`: loads `evals/results/baseline.json` if present, the newest committed `*-storm-replay.json` with at least 500 reports if present, and the `all`-split results file whose git SHA matches the baseline (U9; the urgent row says "all: not measured" until it's committed). It links the run file whose name matches `results_path(baseline)` (falling back to `baseline.json`), then writes the README, or with `--check` exits 1 and prints a diff when they differ. Adds `make evals-report` | `backend/app/evals/__main__.py`, `Makefile`, `backend/tests/evals/test_cli.py` | `--check` on a matching README → 0; after a baseline number changes → 1 with a diff; with no baseline and a "not measured" README → 0; it writes nothing in check mode |
| 4.3 | Rewrite `README.md` in the spec's section order: (1) the pitch; (2) the video and hosted links ("about a minute to wake"; "video coming" until U8); (3) the architecture diagram; (4) the generated results between the markers (all "not measured" for now), with a line saying the numbers come from `baseline.json`, never targets; (5) how it works; (6) running locally (compose, migrate, seed, tunnel); (7) evals and storm commands; (8) limitations (made-up data, one town, not an emergency system, free-tier sleep and pauses, no voice); (9) licences (`evals/dataset/LICENSES.md`, a "not yet generated" note until it exists). Add the CI badge. CI gains the `evals report --readme --check` step. Add the CLAUDE.md command row and a layout line for `docs/` and `deploy/` | `README.md`, `.github/workflows/ci.yml`, `CLAUDE.md` | `make evals-report` followed by `--check` exits 0; the CI step runs green; the existing README's setup content survives in section 6 |
| 4.4 | **(Checkpoint, user plus agent)** Once the user commits `baseline.json`, the matching `all`-split results file (U9) and the 500-report storm results: `make evals-report`, then review that every number matches its file | `README.md` | `--check` exits 0 in CI. A human read of every row against its JSON |

### Phase 5: demo video

| # | Task | Files | Test |
|---|---|---|---|
| 5.1 | `docs/demo-script.md`: the spec's table, with 0:40–1:00 using the **text** fallback (voice was cut, D12). The setup checklist: `make up` with `EXTRACTION_MODE=live` and a key; `INTAKE_PASSCODE` unset; the frontend dev server or the hosted image; `cloudflared tunnel --url …` (built app preferred, per the security note); a seeded quiet map (`make reset`, `make migrate`); a fallen-tree photo taken in Pleasanton; a second phone position about 40 m away. Storm segment: `make storm REPORTS=300 DURATION=2m`, recorded at 1× and sped up in the editor, ending on the "0 lost" line. Narration lines word for word; the README results shot. The fallbacks: a Gemini limit or a failed tunnel → record the laptop browser in a phone-sized window | `docs/demo-script.md` | A dry run by the agent in a 375 px browser window of every step that doesn't need a phone; each step's screen exists (Features 7 and 8 must be merged) |
| U9 | **User:** beside the baseline, run `make evals-run SPLIT=all` from the **same commit** and commit its `evals/results/<date>-<sha7>-all-replay.json` (Q5). `evals report` pairs the two by git SHA | none | the README's urgent row shows the test split and `all` |
| U8 | **User:** record and upload; send the link | none | the link goes into the README (a one-line edit in task 4.4's commit, or its own) |

**Task count:** 48 code or doc tasks (1.1–1.4, 2.0–2.21, 3.1–3.9, B1–B5, 4.1–4.4, 5.1), plus 10 user steps (U1–U9 with U4a).

---

## Parallel or sequential

| Group | Tasks | Needs | Can run alongside |
|---|---|---|---|
| A: CI | 1.1 → 1.2 → 1.3 → 1.4 → U1 | `main` only | Feature 7, Feature 8, everything below |
| B: README generator | 4.1 → 4.2 → 4.3 | 1.1 (for the CI step in 4.3) | A, C, Features 7 and 8 |
| C: hardening, backend | 2.0 → {2.1 → 2.2 → 2.3}, {2.4 → 2.5}, {2.6 → 2.7}, {2.8 → 2.9}, 2.10, 2.11, 2.12, 2.13, 2.14, {2.15 → 2.16}, 2.21 | 2.0 first. 2.7 needs 2.5 and 2.6 | Features 7 and 8 (conflicts: `main.py`, `deps.py`, the auth guard list; rebase small) |
| D: hardening, frontend | 2.17 → 2.18 → 2.19; 2.20 (after 2.5) | 2.16 for a real backend (tests mock it) | C |
| E: packaging | 3.1 → 3.2; 3.3; 3.4; then 3.6 → 3.5 → 3.7 → 3.8 → 3.9 | C done (the hosted guard must exist before any image runs hosted). **3.6 waits for Features 7 and 8 to be merged**, so the image carries their screens | — |
| F: deploy | U2, U3 steps 1–5 (anytime), then U4a → U3 step 6 → U4 → U5 → U6 | E on `main` | — |
| G: replay button | B1 → B2 → B3 → B4 → B5 | Feature 7's close (B3, B5); E (B4's Dockerfile edit) | F |
| H: wrap-up | 4.4, 5.1, U8 | the user's baseline and storm; Features 7 and 8 | — |

**If time runs short (week-4 order):** cut the video's polish (a plain recording is fine), then group G, then groups E and F together with the hosted-only parts of C and D (2.9–2.11, 2.15–2.19 only matter once the demo is hosted). **Never cut** A, B, 2.4–2.5 (the health split) or 4.4.

---

## Testing plan: spec edge cases and testing criteria → tests

| Spec item | Test |
|---|---|
| EC1 Render asleep | `scripts/wake.sh` checks (3.9); the README note (4.3); the existing `AppConfigProvider.test.tsx` "becomes slow at 8 s" (the design wins, reconciliation row 12) |
| EC2 Supabase paused → health 503 | `test_health_api.py::test_public_health_is_503_when_the_database_is_unreachable` (2.5); `docs/deploy.md` restore steps (3.8) |
| EC3 Gemini limit during a demo | existing `tests/test_extraction_quota.py`, `test_worker_quota_e2e.py`, `PausedBanner`/`QueueStatus.test.tsx`; B1's `test_simulator_replay_only.py` proves the replay fallback spends nothing |
| EC4 stale cache in CI | existing `test_extraction_replay_jsonl.py` (`REPLAY_CACHE_MISS` on the first attempt); the baseline gate's precheck fails once `baseline.json` exists (1.2); the CI failure hint (1.2) |
| EC5 migration fails, or wasn't applied | 2.21's `test_schema_check.py`; 3.6: a hosted container against a database one behind never answers health; U4a step 3 shows a failed migration on the laptop before anything deploys; `test_migrations.py` runs in CI's `backend` job (a broken migration fails before `main`) |
| EC6 OOM on 512 MB | 3.5's measured peaks; existing `test_worker_lease.py` / `test_lease_keeper.py` (leased jobs come back); 2.10's upload slots |
| EC7 `MEDIA_STORE=local` on Render | `test_hosted_settings.py::test_local_media_is_refused_when_hosted` (2.1); `test_hosted_startup.py` (2.3) |
| EC8 secrets in logs or CI | `test_secret_masking.py` (2.2); the CI secrets grep (1.2) |
| EC9 flooding intake | `test_client_ip.py`, `test_client_ip_routes.py` (2.6, 2.7); `test_intake_daily_cap.py` (2.9); `test_intake_upload_slots.py` (2.10); `test_intake_access.py` (2.15); `test_simulated_received_at_bound.py` (2.11) |
| EC10 cookie between phone and dispatcher | `test_spa.py` (same origin, 3.3); the hosted guard requires `COOKIE_SECURE` (2.1) |
| TC: CI under 10 minutes with no secrets | 1.4 timings; U1 |
| TC: the image serves `/` and `/api/v1/health` | 3.6 |
| TC: fresh Supabase plus Render; a phone report with a photo | U5 steps 1–5 |
| TC: `wake.sh` exits 0 | 3.9 |
| TC: `evals report --readme` rewrites only the marked section | `test_readme.py` (4.1); `test_cli.py` (4.2) |
| TC: evals with model hosts blocked | the CI dead-proxy step plus `pytest -m "eval or storm"` (1.2) |
| TC: budget used up → `run_at` at the next midnight, plus the banner | existing `test_extraction_quota.py`, `test_queue_defer.py`, `QueueStatus.test.tsx` (nothing new) |
| TC: README check fails on a mismatch | `test_cli.py::test_check_fails_when_the_readme_differs` (4.2) |

**Security carry-overs → tasks**

| Carry-over | Task |
|---|---|
| Public health shows too much (F1, MEDIUM) | 2.4, 2.5, 2.20 |
| Least-privilege database role (F1, MEDIUM) | 2.14, 2.21, U3 step 6, U4a (the owner credential never reaches Render) |
| `DATABASE_URL` required in production (F1, LOW) | 2.1 |
| `/docs`, `/redoc`, `/openapi.json` (F1 and W1, LOW): **decided off when hosted** | 2.3 |
| Pin base images or use Dependabot (F1, LOW): both | 1.3 |
| Rate limits on the real client IP (W1, MEDIUM) | 2.6, 2.7, U5 step 3 |
| Dev credentials can't reach a hosted copy (W1, MEDIUM) | 2.1 (`KNOWN_DEV_SECRETS`, `.env.example`, `COOKIE_SECURE`) |
| Security headers (W1, LOW) | 2.13, 3.7 |
| No Vite dev server through a tunnel except short tests (W1, LOW) | 3.3 and 3.6 (the hosted demo serves the build); 5.1 prefers the built app |
| Photo decoding sized for 512 MB (W1 round 2, MEDIUM) | 3.5, 3.8 (`PHOTO_MAX_CONCURRENT_DECODES=1`, `MAX_PHOTO_PIXELS=24000000`) |
| Bound uploads waiting for a decode (W1 round 2, LOW) | 2.10 (a concurrency cap before the body is read) |
| Per-sender daily intake cap (W2, MEDIUM) | 2.8, 2.9 |
| Joining incidents on the hosted copy (W2, MEDIUM) | **Accepted for the demo (Q3):** the baseline's merge settings, with no new code. Documented in `docs/deploy.md` and README Limitations (3.8, 4.3); undo is the remedy |
| D9 isn't a trust boundary (W2, LOW) | no code: documented in README Limitations (4.3) and `docs/deploy.md` |
| Lock waits (W2, LOW) | 2.12 |
| Bound `simulated_received_at` (F9, LOW) | 2.11 |
| Sessions can't be revoked; prompt-injected hazards (accepted) | README Limitations (4.3) |

---

## Gate 2 checklist

- [x] Every must-have maps to tasks:
  - CI → 1.1–1.4;
  - single Render service → 3.3, 3.4, 3.6, 3.8;
  - Supabase → 2.14, 2.21, 3.1, 3.2, U3, U4a (migrations from the laptop, Q6);
  - settings and secrets → 2.0–2.3, 3.8;
  - free-tier guardrails → 3.8 (docs), with the budget already built;
  - waking → 3.9;
  - README → 4.1–4.4;
  - demo video → 5.1, U8.
- [x] Every security carry-over maps to a task (the table above). All of them land before U4.
- [x] **CI stays green before the user's evals exist:** the baseline gate skips; the storm step is conditional with a notice; the README check passes on "not measured" rows. It **fails** once `baseline.json` exists and the cache is missing or stale.
- [x] **CI uses no secrets** (grep step), runs the same on fork PRs, has read-only permissions, and pins its actions to SHAs.
- [x] **No model is called in CI:** `pytest-socket`, the dead proxy, an empty key, and the replay-only providers. On the hosted demo, the replay button never calls a model (B1).
- [x] **No migration;** the ORM models are unchanged; `test_model_drift.py` is unaffected. The role is a script and is tested (2.14).
- [x] **Layering:** routers stay thin (`health`, `reports`, `storm`); `StormReplayManager` returns its own dataclasses; SQL lives only in `StormReplayRepository`; `readme.py` is pure and guarded.
- [x] **Reports never change:** the reset closes incidents through Feature 7 (B3 asserts byte-identical reports).
- [x] **The approved designs bind the frontend:** the passcode gate follows report-intake screen 0; the waking states stay as designed; the replay buttons reuse Feature 7's `ConfirmDialog` and the existing button and toast patterns.
- [x] Tests come first in every task; no task touches more than 3 files (2.5, 2.7 and B1 note how to split if a fourth file appears).
- [x] User steps are numbered, exact and free-tier only, with a stop rule for any payment prompt.
- [x] The README never shows a target as a result (4.1's test).

---

## Decisions made without asking

- **The dead-proxy guard in CI** instead of a firewall action. It needs no extra action or privileges, and it covers the storm's subprocesses, which `pytest-socket` can't reach.
- **The storm and the chaos tests run in CI's `evals` job.** They use the fixture dataset, so they're meaningful before the real dataset exists. Task 1.4 trims the chaos repeats only if the time budget needs it.
- **Push on every branch, with fork PRs.** Same-repo PRs are skipped, so the spec's "a push to a branch runs CI" holds without double runs.
- **`DEPLOY_ENV=hosted`, auto-detected from `RENDER`,** is one switch for every production check. **Alternative:** several flags (`APP_ENV`, `COOKIE_SECURE` as the trigger). One switch can't be half-set.
- **The hosted demo uses the baseline's merge settings** (lead, Q3). The README's numbers then describe the system a visitor sees.
- **An upload concurrency cap (503 with Retry-After), not a peek at the rate limit before reading.** A peek would 429 a resident's legitimate retry of an already-accepted report, and only a global cap bounds memory when many IPs send at once.
- **A daily cap of 25 per IP on the hosted demo** (default 50 locally; confirmed by the lead, Q4). This allows a recruiter's honest testing, while one sender can spend at most 25 of the 200 calls a day (about 50 with the embedding).
- **The worker gets its own engine** for `lock_timeout`, so API requests keep the server default. `lock_timeout` is off locally and in the storm, and 10 s on the hosted demo, where the worker runs one job at a time.
- **Small pools on the hosted demo** (`DB_POOL_SIZE=3`, `DB_MAX_OVERFLOW=2`, plus the worker's 2). The Supabase session pooler holds one server connection per client connection, and the free tier's pool is small.
- **Docs are off when hosted** (`docs_url=None`), rather than behind dispatcher auth, which would need custom routes.
- **A root build context with targets,** so compose keeps building only the API image (`target: app`), and Render builds the default `hosted` target with the frontend.
- **The README generator uses its own small `StormSummary` model** rather than importing `app/storm/runner.py`, which keeps `readme.py` pure.

## Risks

- **Render's `X-Forwarded-For` depth isn't documented.** U5 step 3 measures it; until then `TRUSTED_PROXY_HOPS=1` is a guess. If it's wrong, one sender can still use up a shared bucket. The daily model budget and the upload cap still bound the cost.
- **Supabase key formats are changing** (new `sb_secret_` keys versus the legacy `service_role` JWT). The Storage REST API may want the legacy key in `Authorization`. 3.1 sends both headers; U3 step 4 has the fallback.
- **Supabase may run Postgres 17,** and its PostGIS or pgvector versions may differ from the local `postgres:16` image. The migrations use only `CREATE EXTENSION IF NOT EXISTS`, `geography`, `HNSW` and GIST, all of which pgvector ≥ 0.5 and PostGIS 3 support. The first deploy's migration log is the check.
- **Deploying before U4a** is the likeliest mistake. It's safe, because 2.21 refuses and Render keeps the previous version, but the demo then runs old code until U4a is done. `docs/deploy.md` puts U4a first in the release checklist.
- **Custom roles through Supavisor** (`triage_app.<ref>`) should work on the session pooler. If they don't, U5 fails at the first query. The fallback (using the owner URL in Render) would need the lead to relax the Q6 guard, so ask before doing it.
- **Supabase's 7-day pause may not count pooler queries as activity.** Edge case 2's manual restore is the fallback, and it's the first item in the pre-demo checklist.
- **The 512 MB limit** with LangGraph, google-genai and the in-process worker is unmeasured until 3.5.
- **SSE through Render's proxy:** the 15 s heartbeat should keep it open. 3.7 checks this locally only; U5 step 4 checks it on Render.
- **CI time:** the backend suite's length is unmeasured; 1.4 measures it before U1.

## Questions I couldn't settle

All six were answered by the lead on 2026-12-24; see *Lead decisions* at the top. None are open.

## What other week-4 plans must provide or agree on

- **Feature 7 (incident detail):**
  - `GET /api/v1/report/photo` must read through `MediaStore.get` (from `get_media_store`), not the filesystem, so the Supabase store works.
  - Phase 3b needs a close operation callable from a manager, with reason `invalid`, a note and an actor, following R1. B3 calls it.
  - `ConfirmDialog` must be reusable from `DispatchPage` (B5).
- **Features 7 and 8 (routers):** include their routers in `create_app` **above** the SPA mount (3.3 leaves a comment). Any new public route must be added to `PUBLIC_ROUTES` on purpose, because the hosted demo is internet-facing.
- **Features 7 and 8 (migrations):** Feature 7 owns 0008 and Feature 8 owns 0009; Feature 11 adds none. Both must stay backwards compatible for one deploy (U4a step 5), because the previous version keeps serving until the new one passes its health check. The `triage_app` default privileges cover their new tables, as long as U4a runs as the same owner role that ran U3 step 6.
- **Feature 8 (work orders):** its Gemini calls count against the shared `GEMINI_DAILY_REQUEST_BUDGET` through a reserve of 20 calls (lead). `docs/deploy.md` states the split: about 180 for extraction, 20 reserved for work orders.
- **Frontend, everyone:** the CSP (above) allows only same-origin, `data:`/`blob:` images and OpenFreeMap tiles. No other external origin may be loaded: no CDN fonts, no remote images. Inline `<script>` is blocked.
- **Shared files I edit:**
  - backend: `app/main.py` (middleware, lifespan worker, SPA mount), `app/api/deps.py` (media store, buckets, intake manager), `app/api/routers/reports.py`, `tests/test_dispatcher_auth_guard.py`;
  - frontend: `routes/dispatch/DispatchPage.tsx` (B5 only);
  - repo: `.env.example`, `docker-compose.yml`, `backend/Dockerfile`, `README.md`, `CLAUDE.md`.

  Feature 7 and 8 builders should expect small rebases on these.
- **The user (evals track):** commit `evals/dataset/reports.jsonl`, `evals/cache/extractions-*.jsonl`, `evals/results/baseline.json` and a ≥ 500-report `*-storm-replay.json`. CI and the README switch from "not measured" to measured automatically.
