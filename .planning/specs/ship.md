# Spec: ship

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 11)

---

## Problem

A portfolio project only counts if someone else can see it work and check its claims. Right now nothing runs the tests automatically, nothing is hosted, and nothing stops a README number from drifting away from what was actually measured. The free tiers sleep, pause and have quotas, so a careless deployment would fail at exactly the moment someone opens the link.

## Goal

- **CI:** every push and pull request runs lint, type checks, backend and frontend tests, and the replay evals in GitHub Actions, with **no secrets** and in under 10 minutes.
- **Hosted demo:** a public demo on Render's free tier plus Supabase lets a visitor submit a report from a phone and see it on the dispatcher map. Total cost $0, with no payment method added anywhere.
- **README:** its results table is generated from the committed `evals/results/baseline.json`. It links a two-minute demo video that follows the scope's demo script.

## User Stories

- As the **developer**, I learn within 10 minutes of a push whether I broke lint, types, tests or a metric.
- As a **recruiter or interviewer**, I can open the demo link, wait about a minute while it wakes, submit a report from my phone and see it ranked, or watch the video instead.
- As the **developer before a live demo**, I can run one command that wakes everything and confirms it's healthy.

## Requirements

### Must have

1. **CI: `.github/workflows/ci.yml`,** run on pull requests and pushes to `main`. Three jobs:
   - **`backend`:**
     1. Start the database with `docker compose up -d db`, using the same `db/Dockerfile` image as local, cached with the buildx GitHub Actions cache.
     2. Install with `uv sync --frozen`.
     3. Run `ruff check`, `ruff format --check`, `mypy`, and `pytest -m "not eval"`.
   - **`frontend`:** `npm ci`, `npm run lint`, `tsc --noEmit`, `npm test -- --run`, `npm run build`.
   - **`evals`** (needs `backend`):
     1. Set `EXTRACTOR=replay` and `GEMINI_API_KEY` to empty. A guard fails the job if any model network call is attempted.
     2. Run `pytest -m eval`, which checks against the baseline (Feature 9).
     3. Run `uv run storm run --reports 500 --mode replay --speed 50`. Chaos options are local only.
     4. Upload the results JSON files as artifacts.
   - **No repository secrets are used by CI.** Pull requests from forks behave the same as your own.
2. **Single hosted service on Render's free tier:**
   - **Packaging:** a Docker web service from `backend/Dockerfile`, which is a multi-stage build that compiles the frontend and has FastAPI serve `frontend/dist` as static files. The site and API share one origin, so there's no CORS setup and the session cookie stays first-party.
   - **Startup:** `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Migrations run at startup because Render's free tier has no pre-deploy step.
   - **Worker:** `RUN_WORKER_IN_PROCESS=true` starts one worker loop inside the API's startup and shutdown handler (lifespan), with concurrency 1.
   - **Health check path:** `/api/v1/health`. If a deploy fails the health check, Render keeps the previous version live.
   - **Hosted settings:** `QUEUE_BACKEND=postgres`, `PHOTO_STORE=supabase`, `VOICE_ENABLED=false` (512 MB of RAM can't run faster-whisper), `EXTRACTOR=live` (Gemini only; Ollama isn't hosted).
   - **Guard:** when running on Render, startup refuses `PHOTO_STORE=local`, because Render's disk is wiped on every restart.
3. **Supabase setup** (free project), written up as a checklist in `docs/deploy.md`:
   - Enable `postgis`, `vector` and `uuid-ossp`. The migration also creates them `IF NOT EXISTS`.
   - **Connect through the Session pooler** (port 5432, IPv4). The direct connection is IPv6 only. The transaction pooler would break prepared statements and session behaviour.
   - Create a private storage bucket `report-photos`. The server uploads with the service role key. The dispatcher UI gets **signed URLs** that expire after `PHOTO_URL_TTL_S` (default 600).
   - Run migrations by deploying (they run at startup), or locally with the Supabase connection string.
4. **Settings and secrets:**
   - **Render environment variables:** `DATABASE_URL`, `GEMINI_API_KEY`, `DISPATCHER_PASSWORD`, `SESSION_SECRET`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `PHOTO_STORE`, `QUEUE_BACKEND`, `EXTRACTOR`, `RUN_WORKER_IN_PROCESS`, `VOICE_ENABLED`, `TOWN_NAME`, `TOWN_BBOX`, `TOWN_CENTER`, `INTAKE_RATE_LIMIT_PER_MIN`, `SIMULATOR_TOKEN`.
   - `.env.example` lists all of them with safe placeholder values. Logs mask anything with `KEY`, `SECRET`, `PASSWORD` or `TOKEN` in its name.
   - **GitHub secrets:** only `DEMO_URL`, for the keep-alive workflow. Nothing else.
5. **Free-tier guardrails,** documented in `docs/deploy.md`:
   - **Never add a payment method** to Render, Supabase, Google Cloud or Cloudflare. If a provider asks for one, stop and choose an alternative.
   - **Gemini:** create the API key in AI Studio, in a Google Cloud project with **billing disabled**. A key from a billing-enabled project is charged at paid rates.
   - **`GEMINI_DAILY_CALL_BUDGET`** (default 80% of the free daily limit): when it's used up, new extraction jobs are postponed to the next UTC midnight instead of failing. The dispatcher map shows "Extraction paused: daily model limit reached".
   - **Storm on the hosted demo** runs only in replay mode, so it uses no model calls.
6. **Waking the services:**
   - `scripts/wake.sh <url>` checks `/api/v1/health` every 5 s until it returns 200, then prints the database and queue status. Run it about 5 minutes before any demo.
   - **Keep-alive:** a scheduled GitHub Actions workflow (`keepalive.yml`) runs every 3 days and calls `/api/v1/health`, which queries the database, so the Supabase project doesn't pause after a quiet week. It does **not** try to keep Render awake around the clock.
7. **README:** sections in this order:
   1. One-line pitch.
   2. Demo video link and hosted link, with a note that it takes about 1 minute to wake.
   3. Architecture diagram from the scope doc.
   4. **Results table:** generated by `uv run evals report --readme` from `evals/results/baseline.json`. Every row links its results file and shows numerator/denominator, dataset size and date. A row with no measurement reads "not measured", never the target.
   5. How it works: intake, extraction, merge, priority, approval.
   6. Run locally: `docker compose up`, migrate, seed, tunnel for phone testing.
   7. Evals and storm commands.
   8. Limitations: made-up data, one town, not an emergency system, free-tier behaviour.
   9. Licences: links `evals/dataset/LICENSES.md`.
8. **Demo video:** about 2 minutes, recorded on the **laptop stack** through a Cloudflare Quick Tunnel to a real phone. Voice works there; the hosted demo has no voice. Script in `docs/demo-script.md`:

| Time | Screen | Action and narration |
|---|---|---|
| 0:00–0:10 | Title, then dispatcher map | "After a storm, duplicate and vague reports hide what needs a crew first." |
| 0:10–0:30 | Phone `/report` | Photo of a fallen tree, tap location, submit, confirmation. |
| 0:30–0:40 | Map | The pin appears live with its uncertainty circle and a priority score. |
| 0:40–1:00 | Phone | A voice note about the same tree from about 40 m away: "it's blocking the whole road". **Fallback if Feature 12 is cut:** the same sentence as text. |
| 1:00–1:20 | Incident detail | The two reports are merged, "why merged" shows the distance and similarity, and the priority rises with the reason "Road is blocked". |
| 1:20–1:35 | Work order | Edit one field, then approve. |
| 1:35–1:55 | Map | Storm replay (`storm run --speed`): hundreds of reports collapse into a ranked list. Show the final "0 lost" line. |
| 1:55–2:00 | README results | The measured numbers, with their date. |

### Nice to have
- A `Deploy to Render` button with `render.yaml` (a blueprint for the single free web service).
- CI badge and an "evals last run" badge in the README.
- A dispatcher-only `POST /api/v1/storm/replay` endpoint, so the hosted demo can start a small replay (100 reports) without the CLI, plus `POST /api/v1/storm/reset`, which soft-deletes simulator reports.
- Dependabot for `uv.lock` and `package-lock.json`.

### Out of scope
- Kafka, Ollama or faster-whisper on hosted infrastructure.
- Custom domain, CDN or monitoring beyond `/health`.
- Running more than one hosted instance, or keeping Render awake around the clock.
- Continuous deployment approvals, staging environments, or blue-green deploys. Render deploys automatically from `main`.
- Any paid tier.

---

## Data Model

No database changes. Hosted data lives in the Supabase project created from the same migrations.

## API Changes

None required. It uses `GET /api/v1/health` from Feature 1. The optional storm endpoints in the nice-to-have list would follow the shared contracts: `POST`, dispatcher session required, response `{ "run_id": "...", "reports": 100 }`.

## UI Changes

- A banner on the dispatcher map when extraction is paused because the daily model limit was reached (requirement 5).
- None otherwise. The frontend is served from the same origin as the API.

---

## Edge Cases

1. **Render is asleep when a visitor arrives.** The first request takes about 1 minute. The README says so, and the frontend shows "Waking up the demo…" when the first health check takes longer than 3 s.
2. **Supabase is paused** (the keep-alive failed or was turned off). The health check returns 503 because the database is unreachable. Restoring is manual: in the dashboard, choose "Restore project", which takes a few minutes. `docs/deploy.md` lists this as the first thing to check before a demo.
3. **The Gemini daily limit runs out during a demo.** Jobs are postponed, not failed. The demo falls back to the storm replay, which uses no model calls, or to the video.
4. **The extraction cache is stale in CI** (prompt version changed). The evals job fails with `REPLAY_CACHE_MISS` and tells you to run `evals record` locally and commit the cache. CI never calls a model.
5. **A migration fails at startup on Render.** The new version fails its health check and Render keeps the previous one live. The failure appears in the deploy logs.
6. **Out of memory on 512 MB.** The worker runs with concurrency 1, voice is disabled, and photos are resized on the phone (Feature 2). If Render restarts the service, the jobs it held are picked up again after their leases expire, so nothing is lost.
7. **Photo storage is misconfigured** (`PHOTO_STORE=local` on Render). Startup refuses to run, with a clear error message.
8. **A secret appears in logs or in CI.** Settings whose names include `KEY`, `SECRET`, `PASSWORD` or `TOKEN` are masked in logs. CI has no secrets to leak.
9. **Someone floods the public intake form.** The per-IP rate limit (shared contracts) and the daily model-call budget limit both the cost and the noise. Simulator traffic needs `SIMULATOR_TOKEN`.
10. **Session cookie problems between the phone and the dispatcher screen.** One origin and a first-party cookie avoid any cross-site settings. The resident form needs no cookie.

---

## Testing Criteria

### Happy path
- A push to a branch runs `backend`, `frontend` and `evals`, and all pass in under 10 minutes with no secrets configured.
- `docker build backend/` produces an image that serves both `/` (the frontend) and `/api/v1/health`.
- A fresh Supabase project plus a Render deploy: `/api/v1/health` returns 200; a report submitted from a phone shows up on the hosted map; its photo loads through a signed URL.
- `scripts/wake.sh` exits 0 once the service is healthy.
- `evals report --readme` rewrites only the section between the results markers, and the numbers match `baseline.json`.

### Edge cases
- The evals job with networking to model hosts blocked still passes (replay only).
- Startup with `PHOTO_STORE=local` on Render fails with a clear message.
- With the call budget used up, a submitted report is accepted, its job's `run_at` is the next UTC midnight, and the banner appears.
- A broken migration on a branch fails the `backend` job before it reaches `main`.
- The README check fails if the README results table differs from `baseline.json` (a test runs `evals report --readme --check`).

---

## Dependencies

- **Feature 1:** `/health`, migrations, Docker image.
- **Feature 2:** `PhotoStore` with a Supabase version; photos resized on the phone; rate limit; `SIMULATOR_TOKEN`.
- **Feature 3:** the `EXTRACTOR` setting; support for the daily call budget.
- **Features 4, 7 and 8:** the screens shown in the demo.
- **Feature 9:** `evals run`, `storm run`, `baseline.json`, `evals report --readme`.
- **Feature 12** (optional): voice in the video. There's a text fallback.
- **Accounts on free tiers only:** GitHub, Render, Supabase, Google AI Studio, Cloudflare (Quick Tunnel needs no account).

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (CI under 10 min with no secrets; $0 hosted demo; README generated from baseline)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] Data model: none
- [x] Column types: not applicable
- [x] Soft delete: not applicable (the optional storm reset uses soft delete)
- [x] Endpoints follow `/api/v1` RPC conventions (optional storm endpoints)
- [x] 10 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed

---

## Decisions made without asking

- **FastAPI serves the built frontend from one Render service.** *Alternative:* a separate Render static site. One origin avoids CORS and cross-site cookie problems, and wakes as one unit.
- **CI starts the database with `docker compose up -d db`.** *Alternative:* a GitHub Actions service container. Service containers can't build `db/Dockerfile`, and publishing the image to GHCR adds another moving part. Compose keeps CI identical to local.
- **Migrations run at container startup.** *Alternative:* Render's pre-deploy command, which isn't available on the free tier. One instance means there's no migration race.
- **The worker runs in-process on Render** (lifespan task, concurrency 1). *Alternative:* a separate Render background worker, which isn't free.
- **Session pooler for Supabase.** *Alternative:* the direct connection (IPv6 only) or the transaction pooler (breaks prepared statements).
- **Private bucket with signed URLs.** *Alternative:* a public bucket. Even though the photos are made-up, a public bucket teaches the wrong habit and lets anyone list the files.
- **Voice disabled on the hosted demo.** The video shows it from the laptop. *Alternative:* the tiny Whisper model on 512 MB, which risks running out of memory and is slow.
- **A daily Gemini call budget that postpones jobs** instead of failing them. *Alternative:* letting the API's 429 rate-limit errors cause retries until the job fails. Postponing keeps "0 failed" true and is clearer in the UI.
- **Keep-alive every 3 days, for Supabase only.** *Alternative:* pinging every 10 minutes to keep Render awake. That uses up the monthly free hours and goes against the spirit of the free tier.
- **The CI evals check against the baseline,** not the targets (inherited from Feature 9).
- **The demo video is recorded on the laptop stack,** not the hosted demo. That allows full features, no cold starts and a repeatable take.

## Open questions for the user

1. Is a keep-alive ping every 3 days acceptable, or do you prefer to wake Supabase by hand before each demo?
2. Do you want the optional hosted "Replay storm" button, or is the CLI plus the video enough? It adds two endpoints and a little dispatcher UI.
3. **Contract requests (not changes):**
   - `GEMINI_DAILY_CALL_BUDGET` and postponing jobs belong in Feature 3.
   - The "Extraction paused" banner belongs in Feature 4.
   - `PHOTO_URL_TTL_S` and signed URLs belong in Feature 2 / Feature 7.

   Please confirm.

---

## Reconciliation (2026-12-22)

See `_shared-contracts.md` → *Cross-spec resolutions*. Where this spec says otherwise, these win:

- **R5:** the setting is `EXTRACTION_MODE`. CI runs with `EXTRACTION_MODE=replay` against the committed JSONL cache.

---

## Open questions resolved (2026-12-22)

The user accepted the defaults. See `_shared-contracts.md` → *User decisions*.

- D5: `INTAKE_PASSCODE` set in hosted settings; voice off; a GitHub Actions job keeps Supabase awake every 3 days; the 'Replay storm' button is enabled.

---

## Carried over from the Feature 1 security review (2026-12-22)

These must be handled before the hosted demo goes live:

- **The public `/api/v1/health` endpoint shows too much (MEDIUM).** It returns exact extension versions and queue counts for each status, and each call runs a `GROUP BY`. The public route should return only `{status}` for Render's health check; the details move behind the dispatcher session.
- **Least-privilege database role (MEDIUM).** Migrations run as the owner role. The API and worker connect as a role that can only read and write the app's tables, not as a superuser.
- **`DATABASE_URL` must be required in production (LOW).** Fail at startup instead of falling back to the development credentials, for example when `APP_ENV=production`.
- **Decide deliberately whether `/docs`, `/redoc` and `/openapi.json` stay public (LOW).**
- **Pin base images to digests, or let Dependabot bump them (LOW):** `python:3.12-slim`, `uv`, `postgres:16`.

---

## Carried over from the week-1 slice security review (2026-12-22)

These must be done before the hosted demo goes live:
- **Rate limits key on the real client IP (MEDIUM).** Behind Render or Cloudflare, `request.client.host` is the proxy, so one attacker can use up the login limit (5/min) and the intake limit (10/min) for every user. Run uvicorn with `--proxy-headers --forwarded-allow-ips=<Render's proxy range>`, or take the right-most untrusted hop from `X-Forwarded-For` in one shared helper used by auth and intake. **Never** use `--forwarded-allow-ips='*'`: it makes the header spoofable and lets the in-memory limiter's key set grow without bound.
- **Dev credentials can't reach a hosted copy (MEDIUM).** `.env.example` holds a working `DISPATCHER_PASSWORD` and a valid `SESSION_SECRET`, and the token salt is in the code, so a hosted copy set up from it would let anyone forge a dispatcher cookie. At startup, refuse to run when either value equals the `.env.example` value and `COOKIE_SECURE=true` (or a `DEPLOY_ENV=hosted` flag). Add `COOKIE_SECURE=true` to the Render variable list.
- **Security headers and API docs (LOW).** Add `X-Content-Type-Options: nosniff`, `frame-ancestors 'none'` / `X-Frame-Options: DENY` and a basic CSP; the dispatcher page mustn't be frameable once approve and reject exist. Turn off `/docs` and `/openapi.json` (`docs_url=None`) or put them behind dispatcher auth.
- **No Vite dev server through a tunnel for anything but short phone tests (LOW).** The hosted demo serves the built app.

Accepted for the prototype and tracked:
- **Sessions can't be revoked:** tokens are stateless, so a copied cookie stays valid for 12 h, and changing `DISPATCHER_PASSWORD` doesn't end existing sessions. Optional fix: put a `session_epoch` (or a password hash) in the signed payload.
- **Prompt injection can inflate the model's hazard flags.** This is a Feature 6 design input: cap the points a single report can earn, weight multi-report incidents, and show when the reasons came from one report.

From the round-2 security review (2026-12-23). These estimates come from buffer sizes and haven't been measured:
- **Size photo decoding for 512 MB (MEDIUM).** JPEG decodes at reduced scale. PNG, WebP and HEIF still decode at full size, roughly 200–340 MB each at the 40 MP cap. On Render set `PHOTO_MAX_CONCURRENT_DECODES=1` and `MAX_PHOTO_PIXELS=24000000`; 24 MP still covers phone photos. Measure peak memory with one HEIF at the cap before going live.
- **Bound uploads waiting for a decode (LOW).** Each request holds its photo (up to 10 MiB) in memory before it waits for a decode slot, and before the rate limit runs. Cap concurrent `/reports` requests before `read()`, or run the per-IP rate check before reading the photo.

---

## Carried over from the week-2 security review (2026-12-24)

These must be handled before the hosted demo goes live:

- **A per-sender daily intake cap (MEDIUM once hosted).** One sender who varies the content gets a cache miss on every report and can spend the 200-call daily Gemini budget in about 15–20 minutes. Extraction then pauses for everyone until 00:00 UTC. No reports are lost, because jobs are deferred and their attempts refunded. Add a per-IP daily cap on top of the per-minute limit, after the proxy-IP fix above.
- **Joining incidents on the hosted copy (MEDIUM).** With `MERGE_ALLOW_INCIDENT_MERGE=true`, one crafted report can join two separate real incidents. The sender picks the GPS point and writes text similar to both, and one incident drops off the map until a dispatcher undoes it. Turn the setting off for the hosted demo, or only absorb an incident when its own centroid is within `MERGE_MAX_DISTANCE_M` of the survivor's.
- **D9 is a quality gate, not a trust boundary (LOW).** The confidence is the model's own number, so text in the report can push a doubtful report over 0.4. Treat model output as untrusted input to merging and ranking, as the prompt-injection item above already says.
- **Lock waits (LOW).** Worker sessions have no `lock_timeout`, and the damage-type advisory lock is held through priority recalculation. Set a `lock_timeout` for worker sessions.

## Carried over from the Feature 9 phase-2 security review (2026-12-24)

- **Bound `simulated_received_at`** before the hosted demo goes live, if `SIMULATOR_TOKEN` is ever set there. With the token, a report can carry any date, so a leaked token could date reports years away and distort merge windows and ranking. The eval harness uses a fixed 2026 base date and the storm spans hours, so pick a bound that still fits both (for example, within a year of now). The token itself must be at least 32 characters whenever it is set; that check is in config since phase 2.
