import signal
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import JobStatus
from app.models.queue_jobs import QueueJob
from app.queue.base import Job
from app.queue.postgres import PostgresQueue
from app.worker.main import NO_HANDLER_ERROR, Worker, install_signal_handlers

WORKER_ID = "worker-test"
TOPIC = "extract_report"
# Long enough that a test would hang visibly if the loop waited a full interval after stop().
LONG_POLL_INTERVAL_S = 30


def _settings(**overrides: Any) -> Settings:
    fields: dict[str, Any] = {"worker_id": WORKER_ID, "worker_topic": TOPIC}
    fields.update(overrides)
    return Settings(_env_file=None, **fields)


class StoppingQueue:
    """A queue double that asks the worker to stop the first time it is polled."""

    def __init__(self) -> None:
        self.worker: Worker | None = None
        self.claims = 0

    def enqueue(
        self, session: Session, topic: str, payload: dict[str, Any], dedupe_key: str
    ) -> uuid.UUID:
        raise NotImplementedError

    def claim(self, topic: str, worker_id: str, limit: int) -> list[Job]:
        self.claims += 1
        assert self.worker is not None
        self.worker.stop()
        return []

    def complete(self, job_id: uuid.UUID, worker_id: str) -> None:
        raise NotImplementedError

    def fail(self, job_id: uuid.UUID, worker_id: str, error: str) -> None:
        raise NotImplementedError

    def stats(self) -> dict[str, int]:
        raise NotImplementedError


@pytest.fixture
def queue(session_factory: sessionmaker[Session]) -> PostgresQueue:
    return PostgresQueue(session_factory, _settings())


def test_one_iteration_with_no_jobs_runs_cleanly(queue: PostgresQueue) -> None:
    worker = Worker(queue, _settings())

    assert worker.run_once() == 0


def test_claimed_job_is_failed_with_no_handler(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    with session_factory() as session:
        job_id = queue.enqueue(session, TOPIC, {"report_id": "r1"}, dedupe_key="r1")
        session.commit()
    worker = Worker(queue, _settings())

    assert worker.run_once() == 1

    with session_factory() as session:
        job = session.scalars(select(QueueJob).where(QueueJob.id == job_id)).one()
    assert job.last_error == NO_HANDLER_ERROR
    assert job.attempts == 1
    # One failed attempt out of several schedules a retry rather than failing for good.
    assert job.status == JobStatus.PENDING
    assert job.locked_by is None


def test_only_the_configured_topic_is_claimed(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    with session_factory() as session:
        queue.enqueue(session, "some_other_topic", {}, dedupe_key="x")
        session.commit()

    assert Worker(queue, _settings()).run_once() == 0


def test_batch_size_limits_each_claim(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    with session_factory() as session:
        for key in ("a", "b", "c"):
            queue.enqueue(session, TOPIC, {}, dedupe_key=key)
        session.commit()

    assert Worker(queue, _settings(worker_batch_size=2)).run_once() == 2


def test_stop_before_run_returns_without_polling() -> None:
    fake = StoppingQueue()
    worker = Worker(fake, _settings())
    fake.worker = worker
    worker.stop()

    worker.run()

    assert fake.claims == 0


def test_stop_during_iteration_ends_the_loop_without_waiting() -> None:
    fake = StoppingQueue()
    worker = Worker(fake, _settings(queue_poll_interval_s=LONG_POLL_INTERVAL_S))
    fake.worker = worker

    worker.run()

    assert fake.claims == 1


@pytest.fixture
def restore_signal_handlers() -> Iterator[None]:
    saved = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    yield
    for sig, handler in saved.items():
        signal.signal(sig, handler)


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
def test_signal_sets_the_stop_flag(sig: signal.Signals, restore_signal_handlers: None) -> None:
    worker = Worker(StoppingQueue(), _settings())
    install_signal_handlers(worker)

    handler = signal.getsignal(sig)
    assert callable(handler)
    handler(sig, None)

    assert worker.stopped
