from datetime import timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import JobStatus
from app.queue.postgres import PostgresQueue
from tests.test_queue_complete_fail import (
    MAX_ATTEMPTS,
    add_job,
    claim_one,
    db_now,
    expire_lease,
    load,
)

LEASE_S = 60


@pytest.fixture
def queue(session_factory: sessionmaker[Session]) -> PostgresQueue:
    return PostgresQueue(
        session_factory,
        Settings(_env_file=None, queue_max_attempts=MAX_ATTEMPTS, queue_lease_s=LEASE_S),
    )


def test_heartbeat_extends_a_held_lease(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    expire_lease(session_factory, job_id)

    assert queue.heartbeat(job_id, "worker-a") is True

    job = load(session_factory, job_id)
    assert job.locked_until is not None
    assert job.locked_until > db_now(session_factory) + timedelta(seconds=LEASE_S - 5)
    assert job.status == JobStatus.PROCESSING
    assert job.locked_by == "worker-a"
    assert job.attempts == 1


def test_heartbeat_after_reclaim_returns_false_and_changes_nothing(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    expire_lease(session_factory, job_id)
    assert claim_one(queue, "worker-b") == job_id
    before = load(session_factory, job_id)

    assert queue.heartbeat(job_id, "worker-a") is False

    after = load(session_factory, job_id)
    assert after.locked_by == "worker-b"
    assert after.locked_until == before.locked_until
    assert after.attempts == before.attempts == 2
    assert after.status == JobStatus.PROCESSING


def test_heartbeat_on_a_finished_job_returns_false(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    queue.complete(job_id, "worker-a")

    assert queue.heartbeat(job_id, "worker-a") is False
    assert load(session_factory, job_id).status == JobStatus.DONE
