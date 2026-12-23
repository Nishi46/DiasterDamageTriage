# Disaster damage triage

A portfolio prototype for triaging non-emergency storm damage in one town. Residents submit made-up damage reports (photo, text, optional voice note, GPS) from a phone. An agent extracts the damage type and location, duplicate reports merge into incidents, rules rank them on a live map, and a dispatcher approves or rejects a drafted work order. It is not an emergency dispatch system, and all report data is fictional. The current code is the foundation: the database schema, the Postgres job queue, a health endpoint, a stub worker and a frontend skeleton.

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
make up                       # db and api (runs migrations, then serves on :8000)
curl localhost:8000/api/v1/health
cd frontend && npm run dev    # http://localhost:5173, proxies /api to :8000
```

`make down` stops the stack and keeps the data. `make reset` also deletes the database volume; it asks first (`CONFIRM=1 make reset` skips the prompt).

The worker is a stub until the extraction feature lands: it claims `extract_report` jobs and fails them with `NO_HANDLER`, so they retry and end as `failed`. That is why `make up` doesn't start it: it runs only under the `stub-worker` Compose profile (`make up-stub-worker`, or `docker compose --profile stub-worker up -d worker`).

## Testing

The backend tests need the `db` service running. They create and migrate a separate `triage_test` database (`TEST_DATABASE_URL`) and truncate its tables between tests.

```sh
make test                     # backend (pytest) and frontend (vitest)
make lint                     # ruff, ruff format --check, mypy and eslint
make fmt                      # ruff --fix and ruff format
```

Run `make help` for every target.
