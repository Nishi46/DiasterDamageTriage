from datetime import timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import JobStatus
from app.queue.postgres import PostgresQueue
from tests.test_queue_complete_fail import (
    MAX_ATTEMPTS,
    TOPIC,
    add_job,
    claim_one,
    db_now,
    expire_lease,
    load,
    make_runnable_now,
)

REASON = "DEFERRED (daily_budget) until 2026-12-24T00:00:00+00:00"


@pytest.fixture
def queue(session_factory: sessionmaker[Session]) -> PostgresQueue:
    return PostgresQueue(session_factory, Settings(_env_file=None, queue_max_attempts=MAX_ATTEMPTS))


def test_defer_returns_the_job_to_pending_at_run_at_and_refunds_the_attempt(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    run_at = db_now(session_factory) + timedelta(hours=2)

    queue.defer(job_id, "worker-a", run_at, REASON)

    job = load(session_factory, job_id)
    assert job.status == JobStatus.PENDING
    assert job.run_at == run_at
    assert job.attempts == 0
    assert job.locked_until is None
    assert job.locked_by is None
    assert job.last_error == REASON


def test_deferred_job_cannot_be_claimed_before_run_at(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    queue.defer(job_id, "worker-a", db_now(session_factory) + timedelta(hours=2), REASON)

    assert queue.claim(TOPIC, "worker-a", limit=1) == []

    make_runnable_now(session_factory, job_id)
    assert claim_one(queue, "worker-a") == job_id


def test_deferrals_never_use_up_attempts(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    for _ in range(MAX_ATTEMPTS + 2):
        claim_one(queue, "worker-a")
        queue.defer(job_id, "worker-a", db_now(session_factory), REASON)

    job = load(session_factory, job_id)
    assert job.status == JobStatus.PENDING
    assert job.attempts == 0


def test_defer_from_a_worker_that_no_longer_holds_the_job_does_nothing(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    expire_lease(session_factory, job_id)
    assert claim_one(queue, "worker-b") == job_id

    queue.defer(job_id, "worker-a", db_now(session_factory) + timedelta(hours=2), REASON)

    job = load(session_factory, job_id)
    assert job.status == JobStatus.PROCESSING
    assert job.locked_by == "worker-b"
    assert job.attempts == 2
    assert job.last_error is None


def test_defer_of_a_done_job_does_nothing(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    queue.complete(job_id, "worker-a")

    queue.defer(job_id, "worker-a", db_now(session_factory), REASON)

    assert load(session_factory, job_id).status == JobStatus.DONE
