# Disaster damage triage

A portfolio prototype for triaging non-emergency storm damage in one town. Residents submit made-up damage reports (photo, text, optional voice note, GPS) from a phone. An agent extracts the damage type and location, duplicate reports merge into incidents, rules rank them on a live map, and a dispatcher approves or rejects a drafted work order. It is not an emergency dispatch system, and all report data is fictional. The current code has the foundation (database schema, Postgres job queue, health endpoint, frontend skeleton) and the extraction worker, which turns each report into structured fields with Gemini and places it on the map as its own incident until merging lands.

## Prerequisites

- Docker with Compose v2
- [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you)
- Node 20 or newer, and npm
- GNU Make (optional; every target is a short command you can run by hand)

## Setup from a fresh clone

```sh
cp .env.example .env          # optional; the defaults already match docker-compose.yml
docker compose up -d db       # Postgres 16 with PostGIS and pgvector, on host port 5435
cd backend && uv sync && cd ..
cd frontend && npm install && cd ..
make migrate                  # alembic upgrade head
make seed                     # optional: 5 sample reports in 3 incidents
```

If port 5435 is taken, set `DB_HOST_PORT` in `.env` and change the port in `DATABASE_URL` and `TEST_DATABASE_URL` to match.

## Running

```sh
make up                       # db, api (runs migrations, then serves on :8000) and the worker
curl localhost:8000/api/v1/health
cd frontend && npm run dev    # http://localhost:5173, proxies /api to :8000
```

`make down` stops the stack and keeps the data. `make reset` also deletes the database and media volumes; it asks first (`CONFIRM=1 make reset` skips the prompt).

### The extraction worker

The worker claims `extract_report` jobs, asks Gemini for the damage type, severity, hazards and a summary, embeds the summary, and places the report as an incident. It needs a free Gemini API key:

1. Create a key in [Google AI Studio](https://aistudio.google.com/apikey) (free tier; no billing).
2. Put it in `.env` as `GEMINI_API_KEY=...`. Compose passes `.env` to the worker.
3. Check the free-tier limits on AI Studio's rate-limit page before a long run; they change.

Without a key, the worker exits at start with a message naming `GEMINI_API_KEY`. `EXTRACTION_MODE=replay` needs no key: it reuses extractions already in the database for reports with the same content, makes no model calls, and fails any report it has no cached answer for with `REPLAY_CACHE_MISS`.

Run it outside Docker with `cd backend && uv run python -m app.worker.main`. A report that still fails after its last attempt is placed as an unclassified incident, so it never disappears from the map. The tests never call a model API: they use fake providers, and `pytest-socket` blocks every connection that isn't to localhost.

### The dispatcher screen

Set `DISPATCHER_PASSWORD` and `SESSION_SECRET` (at least 32 characters) in `.env`, then open http://localhost:5173/dispatch and sign in with any display name and that password. Sign-in is off while `DISPATCHER_PASSWORD` is unset. Until Feature 6 ranks incidents, every new incident shows as "Not ranked yet", and the list refreshes every 5 seconds (week 2 replaces this with a live stream).

### Reporting from a phone

Browsers only share location over HTTPS, so test on a phone through a Cloudflare quick tunnel (free, no account):

```sh
make up
cd frontend && npm run dev
cloudflared tunnel --url http://localhost:5173   # prints an https://….trycloudflare.com address
```

Open that address plus `/report` on the phone, send a photo from somewhere in Pleasanton, then watch it appear on `/dispatch`. Reports from outside the town's bounding box are refused.

## Testing

The backend tests need the `db` service running. They create and migrate a separate `triage_test` database (`TEST_DATABASE_URL`) and truncate its tables between tests.

```sh
make test                     # backend (pytest) and frontend (vitest)
make lint                     # ruff, ruff format --check, mypy and eslint
make fmt                      # ruff --fix and ruff format
```

Run `make help` for every target.
