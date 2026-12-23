import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import JobStatus
from app.models.queue_jobs import QueueJob
from app.queue.postgres import PostgresQueue

TOPIC = "extract_report"
LEASE_S = 30
MAX_ATTEMPTS = 3


@pytest.fixture
def queue(session_factory: sessionmaker[Session]) -> PostgresQueue:
    return PostgresQueue(
        session_factory,
        Settings(_env_file=None, queue_lease_s=LEASE_S, queue_max_attempts=MAX_ATTEMPTS),
    )


def add_jobs(
    queue: PostgresQueue, session_factory: sessionmaker[Session], count: int, topic: str = TOPIC
) -> list[uuid.UUID]:
    with session_factory() as session:
        ids = [queue.enqueue(session, topic, {"n": n}, f"{topic}-{n}") for n in range(count)]
        session.commit()
    return ids


def db_now(session_factory: sessionmaker[Session]) -> datetime:
    with session_factory() as session:
        return session.execute(select(func.now())).scalar_one()


def set_columns(
    session_factory: sessionmaker[Session], job_id: uuid.UUID, **values: object
) -> None:
    with session_factory() as session:
        session.execute(update(QueueJob).where(QueueJob.id == job_id).values(**values))
        session.commit()


def load(session_factory: sessionmaker[Session], job_id: uuid.UUID) -> QueueJob:
    with session_factory() as session:
        return session.get_one(QueueJob, job_id)


def test_claim_leases_jobs_to_the_worker(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    ids = add_jobs(queue, session_factory, 3)
    before = db_now(session_factory)

    jobs = queue.claim(TOPIC, "worker-a", limit=2)

    after = db_now(session_factory)
    assert len(jobs) == 2
    assert {job.id for job in jobs} <= set(ids)
    for job in jobs:
        assert job.status == JobStatus.PROCESSING
        assert job.locked_by == "worker-a"
        assert job.attempts == 1
        assert job.max_attempts == MAX_ATTEMPTS
        assert job.topic == TOPIC
        assert job.locked_until is not None
        lease = timedelta(seconds=LEASE_S)
        assert before + lease <= job.locked_until <= after + lease

    assert len(queue.claim(TOPIC, "worker-a", limit=2)) == 1
    assert queue.claim(TOPIC, "worker-a", limit=2) == []


def test_claim_returns_payload_and_dedupe_key(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    add_jobs(queue, session_factory, 1)

    [job] = queue.claim(TOPIC, "worker-a", limit=1)

    assert job.payload == {"n": 0}
    assert job.dedupe_key == f"{TOPIC}-0"


def test_claim_takes_earliest_run_at_first(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    first, second = add_jobs(queue, session_factory, 2)
    now = db_now(session_factory)
    set_columns(session_factory, first, run_at=now - timedelta(seconds=5))
    set_columns(session_factory, second, run_at=now - timedelta(seconds=50))

    [job] = queue.claim(TOPIC, "worker-a", limit=1)

    assert job.id == second


def test_claim_ignores_other_topics(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    add_jobs(queue, session_factory, 2, topic="other_topic")

    assert queue.claim(TOPIC, "worker-a", limit=5) == []


def test_claim_skips_jobs_scheduled_in_the_future(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    [job_id] = add_jobs(queue, session_factory, 1)
    set_columns(session_factory, job_id, run_at=db_now(session_factory) + timedelta(hours=1))

    assert queue.claim(TOPIC, "worker-a", limit=5) == []


def test_claim_skips_jobs_with_a_live_lease(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    add_jobs(queue, session_factory, 1)
    assert len(queue.claim(TOPIC, "worker-a", limit=1)) == 1

    assert queue.claim(TOPIC, "worker-b", limit=1) == []


@pytest.mark.parametrize("status", [JobStatus.DONE, JobStatus.FAILED])
def test_claim_never_returns_finished_jobs(
    queue: PostgresQueue, session_factory: sessionmaker[Session], status: JobStatus
) -> None:
    [job_id] = add_jobs(queue, session_factory, 1)
    set_columns(session_factory, job_id, status=status)

    assert queue.claim(TOPIC, "worker-a", limit=1) == []


def test_expired_lease_is_reclaimed_by_another_worker(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    [job_id] = add_jobs(queue, session_factory, 1)
    queue.claim(TOPIC, "worker-a", limit=1)
    set_columns(
        session_factory, job_id, locked_until=db_now(session_factory) - timedelta(seconds=1)
    )

    [job] = queue.claim(TOPIC, "worker-b", limit=1)

    assert job.id == job_id
    assert job.locked_by == "worker-b"
    assert job.attempts == 2
    assert job.status == JobStatus.PROCESSING


def test_expired_lease_on_the_last_attempt_marks_the_job_failed(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    """Edge case 2: a job that keeps crashing its worker ends as failed, not in a loop."""
    [job_id] = add_jobs(queue, session_factory, 1)
    set_columns(
        session_factory,
        job_id,
        status=JobStatus.PROCESSING,
        attempts=MAX_ATTEMPTS,
        locked_by="worker-a",
        locked_until=db_now(session_factory) - timedelta(seconds=1),
    )

    assert queue.claim(TOPIC, "worker-b", limit=1) == []

    job = load(session_factory, job_id)
    assert job.status == JobStatus.FAILED
    assert job.attempts == MAX_ATTEMPTS
    assert job.locked_until is None
    assert job.last_error is not None
    assert "lease expired" in job.last_error


def test_claim_rejects_a_limit_below_one(queue: PostgresQueue) -> None:
    with pytest.raises(ValueError, match="limit"):
        queue.claim(TOPIC, "worker-a", limit=0)


def test_lease_expiry_on_the_last_attempt_keeps_the_earlier_error(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    [job_id] = add_jobs(queue, session_factory, 1)
    queue.claim(TOPIC, "worker-a", limit=1)
    queue.fail(job_id, "worker-a", "model timed out")
    set_columns(
        session_factory,
        job_id,
        status=JobStatus.PROCESSING,
        attempts=MAX_ATTEMPTS,
        locked_by="worker-a",
        locked_until=db_now(session_factory) - timedelta(seconds=1),
    )

    assert queue.claim(TOPIC, "worker-b", limit=1) == []

    job = load(session_factory, job_id)
    assert job.status == JobStatus.FAILED
    assert job.last_error == f"model timed out | lease expired after {MAX_ATTEMPTS} attempts"


def test_lease_expiry_without_an_earlier_error_has_no_separator(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    [job_id] = add_jobs(queue, session_factory, 1)
    set_columns(
        session_factory,
        job_id,
        status=JobStatus.PROCESSING,
        attempts=MAX_ATTEMPTS,
        locked_by="worker-a",
        locked_until=db_now(session_factory) - timedelta(seconds=1),
    )

    queue.claim(TOPIC, "worker-b", limit=1)

    assert load(session_factory, job_id).last_error == (
        f"lease expired after {MAX_ATTEMPTS} attempts"
    )
