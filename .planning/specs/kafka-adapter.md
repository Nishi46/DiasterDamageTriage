# Spec: kafka-adapter

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 10, **optional**: the first thing cut if week 3 slips)

---

## Problem

Kafka is worth having on the resume only if it's backed by a measured result, not just named in a list of technologies. The pipeline already guarantees no lost reports by writing each queue job in the same database transaction as its report. Adding Kafka must keep that guarantee, and must not create a second, slightly different processing path that only works on the laptop.

## Goal

Setting `QUEUE_BACKEND=kafka` runs the same pipeline through Kafka with no changes to the intake, extraction or merge code. `uv run storm run --reports 500 --mode replay --chaos kill-worker` passes with **0 lost, 0 duplicate and 0 failed** on the Kafka backend, and the results file is committed. The hosted demo stays on Postgres.

## User Stories

- As the **developer**, I can switch the queue between Postgres and Kafka with one setting and get identical results from the storm replay.
- As an **interviewer reading the README**, I can see a measured claim, such as "500-report replay through Kafka, worker killed mid-run: 0 lost, 0 duplicates", and how the design achieves it.

## Requirements

### Must have

1. **Kafka in Docker:**
   - `apache/kafka` running a single node in KRaft mode (no ZooKeeper).
   - Behind the Compose profile `kafka`, so it starts with `docker compose --profile kafka up`. The default `docker compose up` doesn't start it.
   - Memory capped with `KAFKA_HEAP_OPTS=-Xmx512m`.
2. **Topics,** created at startup by an idempotent `uv run kafka-init` command:
   - `extract_report`: 3 partitions, replication 1, keyed by `report_id`.
   - `extract_report.dlq`: 1 partition.
3. **`queue_jobs` stays the source of truth.**
   - `enqueue` is **unchanged**: it writes the job row in the caller's transaction (the transactional outbox).
   - Kafka only carries `job_id` notifications. Job state (`attempts`, `status`, `last_error`) is always read from and written to `queue_jobs`.
4. **Outbox relay:** a loop inside the worker process.
   - **Selection:** selects `pending` jobs with `run_at <= now()` and `published_at IS NULL`, using `FOR UPDATE SKIP LOCKED`, in batches (`KAFKA_RELAY_BATCH`, default 100).
   - **Producing:** sends `{ "job_id", "topic", "dedupe_key" }` with key `dedupe_key`. The idempotent producer is enabled with `acks=all`, and the relay waits for confirmation (flush).
   - **Marking:** then sets `published_at = now()` in the same database transaction.
   - **Crash after producing, before the update:** the job is republished. That's a duplicate notification, which the consumer handles.
5. **Consumer:** consumer group `extract-workers`, with `enable.auto.commit=false`. For each message:
   1. Load the job by `job_id`.
   2. If the job is `done` or `failed`, **skip it**: commit the offset and continue. This is what makes duplicate messages harmless.
   3. Otherwise mark it `processing`: `attempts + 1`, `locked_by = worker_id`, `locked_until = now() + lease`.
   4. Run the same handler the Postgres backend uses.
   5. **On success:** `complete()`, then commit the offset.
   6. **On error:** `fail()`.
      - Retry: the job goes back to `pending` with a backoff `run_at` and `published_at = NULL`. The relay republishes it when it's due.
      - Out of attempts: the job becomes `failed`, and a copy of the message goes to `extract_report.dlq`.
      - Either way, commit the offset.
   7. The offset is committed only **after** the database write, so a crash in between leads to redelivery, never loss.
6. **Sweeper:** a safety net that runs every 30 s. A `processing` job whose lease has expired, or a `pending` job that was published more than `KAFKA_REPUBLISH_AFTER_S` ago (default 120) and never processed, has `published_at` reset to `NULL` so the relay republishes it. This covers a consumer that crashed after Kafka already counted the message as read.
7. **Processing must be safe to repeat.** This is required of the handler, in Features 3 and 5:
   - running extraction twice only adds a second `report_extractions` row, and the newest one wins;
   - merging a report that already has an active `incident_reports` row does nothing (the unique index backs this up).
8. **Choosing the backend:** `QUEUE_BACKEND=postgres|kafka` (default `postgres`).
   - It selects a `Queue` implementation and a worker loop through a factory.
   - `KAFKA_BOOTSTRAP` (default `localhost:9092`).
   - `/api/v1/health` adds `"queue_backend"` and, for Kafka, `"kafka": "ok"|"unreachable"`.
9. **Python client:** `confluent-kafka`.
10. **Proof:** the storm replay passes all its checks with `QUEUE_BACKEND=kafka`, including `--chaos kill-worker` and an extra `--chaos kill-relay` (the relay is killed mid-run). The results file is committed. The README states the measured numbers and links the file.

### Nice to have
- Consumer lag shown in `/health` and in the storm results (offset lag per partition).
- Throughput comparison against the Postgres backend in the same results file.

### Out of scope
- Kafka in the hosted demo. Render's free tier can't run it.
- Schema registry, Avro, or Kafka exactly-once transactions.
- Debezium or Kafka Connect for change data capture.
- More than one broker, replication above 1, or security settings (TLS/SASL).
- Moving any topic other than `extract_report` onto Kafka.

---

## Data Model

One additive migration, owned by this feature:

| Table | Change | Notes |
|---|---|---|
| `queue_jobs` | Add `published_at TIMESTAMPTZ` (nullable) | NULL means not yet sent to Kafka. The Postgres backend ignores it. |
| `queue_jobs` | Add index `idx_queue_jobs_unpublished` on (`topic`, `run_at`) WHERE `status = 'pending' AND published_at IS NULL` | Used by the relay's selection. |

**Kafka message value (JSON, snake_case):** `{ "job_id": "uuid", "topic": "extract_report", "dedupe_key": "<report_id>" }`. The key is `dedupe_key`, so all messages for one report go to the same partition, in order.

## API Changes

Two fields added to `GET /api/v1/health`:

```json
{ "status": "ok", "queue_backend": "kafka", "kafka": "ok", "queue": { "pending": 0, "processing": 2, "done": 498, "failed": 0 } }
```

If Kafka is unreachable while `QUEUE_BACKEND=kafka`, it returns `503` with `"kafka": "unreachable"`.

## UI Changes

None.

---

## Edge Cases

1. **The relay crashes after producing but before setting `published_at`.** The job is republished, and the consumer skips the second message because the job is already `done`.
2. **A consumer crashes after processing but before committing the offset.** The message is redelivered and skipped because the job is `done`.
3. **A consumer crashes mid-processing.** The offset isn't committed, so the message is redelivered after the rebalance. The job is still `processing` and gets picked up again. Because Kafka gives each partition to one consumer, a new consumer can't overlap with a live one on the same partition.
4. **Kafka is down when a report is submitted.** Intake still succeeds, because the job is only written to Postgres. The relay retries until Kafka is back. Nothing is lost; it's only delayed.
5. **A job fails until it runs out of attempts.** It is marked `failed` in `queue_jobs` and copied to the DLQ topic. The storm reports it as failed, not lost.
6. **The backend is switched while jobs are waiting.** Postgres-backend jobs have `published_at IS NULL`, so the Kafka relay picks them up. Switching back, the Postgres backend claims any job that isn't done, whatever its `published_at`. No job is stranded either way.
7. **A message arrives for a job that doesn't exist** (for example, after a database reset with old messages still in the topic). It is logged, sent to the DLQ and committed.
8. **A rebalance happens mid-batch.** Offsets that haven't been committed are redelivered, and the skip-if-done check handles them.

---

## Testing Criteria

### Happy path
- With `QUEUE_BACKEND=kafka` (Testcontainers Kafka, or the Compose profile), 20 reports submitted through the intake API all end up `done` and in an incident.
- The relay sets `published_at` only after Kafka confirms the message.
- `/health` reports `queue_backend` and `kafka: ok`.

### Edge cases
- The same `job_id` message delivered twice: the handler runs once.
- Kill the consumer mid-message, restart it: the job completes once, with 0 duplicates.
- Kill the relay after producing, before marking: there's a duplicate message, but only one result.
- Kafka stopped while 10 reports are submitted, then restarted: all 10 are processed.
- A handler that always fails: the job becomes `failed` after `max_attempts`, with exactly one DLQ message.
- **Storm proof:** `storm run --reports 500 --mode replay --chaos kill-worker` and `--chaos kill-relay` with `QUEUE_BACKEND=kafka` give 0 lost, 0 duplicates and 0 failed.

---

## Dependencies

- **Feature 1:** the `Queue` interface and `queue_jobs`. This feature adds one column.
- **Features 3 and 5:** handlers that are safe to run twice (requirement 7).
- **Feature 9:** the storm simulator and its checks. A `--chaos kill-relay` option is added to it.
- Docker with about 1 GB of free memory for the broker.

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (500-report replay with chaos on Kafka: 0 lost, duplicate and failed)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] Data model change is additive, with standard types; no new table
- [x] Column type correct (TIMESTAMPTZ)
- [x] Soft delete: not applicable (`queue_jobs` is never deleted)
- [x] Health response example in snake_case JSON
- [x] 8 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed

---

## Decisions made without asking

- **Kafka carries job IDs; `queue_jobs` keeps the state.** *Alternative:* the full payload in Kafka with offsets as the only record of progress. Keeping state in Postgres preserves the no-lost-reports check and lets the storm verify both backends with the same queries.
- **The outbox relay is a polling loop inside the worker.** *Alternative:* Debezium change data capture. Debezium needs more infrastructure than a small optional feature justifies.
- **Add a `published_at` column** (a migration on Feature 1's table). *Alternative:* the relay claims jobs with leases. That would fight the consumer over the same columns and republish jobs while they're still in progress.
- **Retries are handled by `fail()`, which clears `published_at` and sets `run_at`.** *Alternative:* separate retry topics with delays. Reusing the Postgres backoff keeps one retry policy for both backends.
- **Failed jobs are marked `failed` in the database *and* copied to the DLQ topic.** *Alternative:* only the DLQ. The storm's checks read the database.
- **`confluent-kafka` Python client.** *Alternative:* `aiokafka`. The librdkafka-based client is more mature and supports the idempotent producer.
- **KRaft, single node, behind a Compose profile.** *Alternative:* always running Kafka. It would use about 1 GB of memory for a feature that's optional.

## Open questions for the user

1. **Contract and schema flag:** this feature adds `queue_jobs.published_at`, an additive change to Feature 1's schema. Is that acceptable, or should it be included in Feature 1's first migration from the start?
2. If week 3 is tight, should Feature 10 be dropped entirely, or cut down to the happy path without the chaos proof? My recommendation is to drop it entirely: without the measured result, there's little point listing Kafka on the resume.
