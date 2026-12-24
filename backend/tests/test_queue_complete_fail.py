import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import JobStatus
from app.models.queue_jobs import QueueJob
from app.queue.backoff import backoff
from app.queue.postgres import PostgresQueue

TOPIC = "extract_report"
MAX_ATTEMPTS = 3


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        queue_max_attempts=MAX_ATTEMPTS,
        queue_backoff_base_s=2,
        queue_backoff_max_s=60,
    )


@pytest.fixture
def queue(session_factory: sessionmaker[Session], settings: Settings) -> PostgresQueue:
    return PostgresQueue(session_factory, settings)


def add_job(queue: PostgresQueue, session_factory: sessionmaker[Session]) -> uuid.UUID:
    with session_factory() as session:
        job_id = queue.enqueue(session, TOPIC, {}, f"key-{uuid.uuid4()}")
        session.commit()
    return job_id


def claim_one(queue: PostgresQueue, worker_id: str) -> uuid.UUID:
    [job] = queue.claim(TOPIC, worker_id, limit=1)
    return job.id


def db_now(session_factory: sessionmaker[Session]) -> datetime:
    with session_factory() as session:
        return session.execute(select(func.now())).scalar_one()


def load(session_factory: sessionmaker[Session], job_id: uuid.UUID) -> QueueJob:
    with session_factory() as session:
        return session.get_one(QueueJob, job_id)


def make_runnable_now(session_factory: sessionmaker[Session], job_id: uuid.UUID) -> None:
    with session_factory() as session:
        session.execute(update(QueueJob).where(QueueJob.id == job_id).values(run_at=func.now()))
        session.commit()


def expire_lease(session_factory: sessionmaker[Session], job_id: uuid.UUID) -> None:
    with session_factory() as session:
        session.execute(
            update(QueueJob)
            .where(QueueJob.id == job_id)
            .values(locked_until=func.now() - timedelta(seconds=1))
        )
        session.commit()


def test_complete_marks_the_job_done(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")

    queue.complete(job_id, "worker-a")

    job = load(session_factory, job_id)
    assert job.status == JobStatus.DONE
    assert job.locked_until is None
    assert queue.claim(TOPIC, "worker-a", limit=1) == []


def test_complete_from_another_worker_does_nothing(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")

    queue.complete(job_id, "worker-b")

    job = load(session_factory, job_id)
    assert job.status == JobStatus.PROCESSING
    assert job.locked_by == "worker-a"


def test_late_complete_after_a_reclaim_is_ignored(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    """Edge case 3: the slow worker's complete must not overwrite the new holder's work."""
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    expire_lease(session_factory, job_id)
    assert claim_one(queue, "worker-b") == job_id

    queue.complete(job_id, "worker-a")

    job = load(session_factory, job_id)
    assert job.status == JobStatus.PROCESSING
    assert job.locked_by == "worker-b"

    queue.complete(job_id, "worker-b")
    assert load(session_factory, job_id).status == JobStatus.DONE


def test_complete_of_an_unknown_job_does_nothing(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    add_job(queue, session_factory)
    before = queue.stats()

    queue.complete(uuid.uuid4(), "worker-a")

    assert queue.stats() == before


def test_fail_reschedules_with_backoff_and_keeps_the_error(
    queue: PostgresQueue, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    before = db_now(session_factory)

    queue.fail(job_id, "worker-a", "model timed out")

    after = db_now(session_factory)
    job = load(session_factory, job_id)
    delay = timedelta(seconds=backoff(1, settings))
    assert job.status == JobStatus.PENDING
    assert job.attempts == 1
    assert job.last_error == "model timed out"
    assert job.locked_by is None
    assert job.locked_until is None
    assert before + delay <= job.run_at <= after + delay
    assert queue.claim(TOPIC, "worker-a", limit=1) == [], "claimed before its backoff ended"


def test_backoff_grows_with_each_attempt(
    queue: PostgresQueue, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    queue.fail(job_id, "worker-a", "first")
    make_runnable_now(session_factory, job_id)
    claim_one(queue, "worker-a")
    before = db_now(session_factory)

    queue.fail(job_id, "worker-a", "second")

    after = db_now(session_factory)
    job = load(session_factory, job_id)
    delay = timedelta(seconds=backoff(2, settings))
    assert job.attempts == 2
    assert before + delay <= job.run_at <= after + delay


def test_repeated_failures_end_in_failed_and_the_job_is_kept(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    """Edge case 5."""
    job_id = add_job(queue, session_factory)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        assert claim_one(queue, "worker-a") == job_id
        queue.fail(job_id, "worker-a", f"error {attempt}")
        make_runnable_now(session_factory, job_id)

    job = load(session_factory, job_id)
    assert job.status == JobStatus.FAILED
    assert job.attempts == MAX_ATTEMPTS
    assert job.last_error == f"error {MAX_ATTEMPTS}"
    assert job.locked_until is None
    assert queue.claim(TOPIC, "worker-a", limit=1) == []
    assert queue.stats()[JobStatus.FAILED] == 1


def test_fail_from_another_worker_does_nothing(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    expire_lease(session_factory, job_id)
    claim_one(queue, "worker-b")

    queue.fail(job_id, "worker-a", "late failure")

    job = load(session_factory, job_id)
    assert job.status == JobStatus.PROCESSING
    assert job.locked_by == "worker-b"
    assert job.last_error is None


def test_fail_after_complete_does_nothing(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    queue.complete(job_id, "worker-a")

    queue.fail(job_id, "worker-a", "too late")

    job = load(session_factory, job_id)
    assert job.status == JobStatus.DONE
    assert job.last_error is None


def set_columns(
    session_factory: sessionmaker[Session], job_id: uuid.UUID, **values: object
) -> None:
    with session_factory() as session:
        session.execute(update(QueueJob).where(QueueJob.id == job_id).values(**values))
        session.commit()


def test_late_complete_after_lease_expired_on_last_attempt_keeps_failed(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    set_columns(session_factory, job_id, attempts=MAX_ATTEMPTS)
    expire_lease(session_factory, job_id)
    assert queue.claim(TOPIC, "worker-b", limit=1) == []
    # The claim that failed the job leaves locked_by as worker-a, so only the status guards it.
    assert load(session_factory, job_id).locked_by == "worker-a"

    queue.complete(job_id, "worker-a")

    assert load(session_factory, job_id).status == JobStatus.FAILED
    assert queue.stats()[JobStatus.DONE] == 0


def test_complete_after_final_fail_keeps_failed(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    set_columns(session_factory, job_id, attempts=MAX_ATTEMPTS)
    queue.fail(job_id, "worker-a", "final error")
    assert load(session_factory, job_id).locked_by == "worker-a"

    queue.complete(job_id, "worker-a")
    queue.fail(job_id, "worker-a", "error after the end")

    job = load(session_factory, job_id)
    assert job.status == JobStatus.FAILED
    assert job.last_error == "final error"
    assert queue.stats()[JobStatus.DONE] == 0


@pytest.mark.parametrize("action", ["complete", "fail"])
def test_complete_and_fail_ignore_a_pending_job_even_with_matching_locked_by(
    queue: PostgresQueue, session_factory: sessionmaker[Session], action: str
) -> None:
    job_id = add_job(queue, session_factory)
    set_columns(session_factory, job_id, locked_by="worker-a")

    if action == "complete":
        queue.complete(job_id, "worker-a")
    else:
        queue.fail(job_id, "worker-a", "should be ignored")

    job = load(session_factory, job_id)
    assert job.status == JobStatus.PENDING
    assert job.attempts == 0
    assert job.last_error is None


def test_final_fail_marks_the_job_failed_with_attempts_left(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    """A failure that can't succeed on retry (a rejected API key) ends the job at once."""
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")

    queue.fail(job_id, "worker-a", "MODEL_AUTH_REJECTED: Gemini 403", final=True)

    job = load(session_factory, job_id)
    assert job.status == JobStatus.FAILED
    assert job.attempts == 1
    assert job.locked_until is None
    assert job.last_error == "MODEL_AUTH_REJECTED: Gemini 403"
    make_runnable_now(session_factory, job_id)
    assert queue.claim(TOPIC, "worker-a", limit=1) == []


def test_final_fail_from_a_worker_that_no_longer_holds_the_job_does_nothing(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = add_job(queue, session_factory)
    claim_one(queue, "worker-a")
    expire_lease(session_factory, job_id)
    assert claim_one(queue, "worker-b") == job_id

    queue.fail(job_id, "worker-a", "MODEL_AUTH_REJECTED: Gemini 403", final=True)

    job = load(session_factory, job_id)
    assert job.status == JobStatus.PROCESSING
    assert job.locked_by == "worker-b"
