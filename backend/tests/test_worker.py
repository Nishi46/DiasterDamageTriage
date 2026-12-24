import logging
import signal
import threading
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import Settings, WorkerSettingsError
from app.domain.enums import JobStatus
from app.queue.base import Job
from app.worker.main import Worker, install_signal_handlers

WORKER_ID = "worker-test"
TOPIC = "extract_report"
# Long enough that a test would hang visibly if the loop waited a full interval after stop().
LONG_POLL_INTERVAL_S = 30


def _settings(**overrides: Any) -> Settings:
    fields: dict[str, Any] = {
        "worker_id": WORKER_ID,
        "worker_topic": TOPIC,
        "worker_concurrency": 2,
        "queue_poll_interval_s": 0.01,
    }
    fields.update(overrides)
    return Settings(_env_file=None, **fields)


def _job() -> Job:
    now = datetime.now(UTC)
    return Job(
        id=uuid.uuid4(),
        topic=TOPIC,
        payload={"report_id": str(uuid.uuid4())},
        dedupe_key="k",
        status=JobStatus.PROCESSING,
        attempts=1,
        max_attempts=5,
        run_at=now,
        locked_until=now,
        locked_by=WORKER_ID,
    )


class FakeQueue:
    """Hands out `available` jobs; records every claim limit."""

    def __init__(self, available: int = 0, *, fail_polls: int = 0) -> None:
        self.available = available
        self.fail_polls = fail_polls
        self.limits: list[int] = []
        self.topics: list[str] = []
        self.on_claim: Any = None

    def enqueue(
        self, session: Session, topic: str, payload: dict[str, Any], dedupe_key: str
    ) -> uuid.UUID:
        raise NotImplementedError

    def claim(self, topic: str, worker_id: str, limit: int) -> list[Job]:
        self.limits.append(limit)
        self.topics.append(topic)
        if self.on_claim is not None:
            self.on_claim()
        if self.fail_polls:
            self.fail_polls -= 1
            raise OperationalError("SELECT", {}, Exception("connection refused"))
        count = min(limit, self.available)
        self.available -= count
        return [_job() for _ in range(count)]

    def complete(self, job_id: uuid.UUID, worker_id: str) -> None:
        raise NotImplementedError

    def fail(self, job_id: uuid.UUID, worker_id: str, error: str, *, final: bool = False) -> None:
        raise NotImplementedError

    def defer(self, job_id: uuid.UUID, worker_id: str, run_at: datetime, reason: str) -> None:
        raise NotImplementedError

    def heartbeat(self, job_id: uuid.UUID, worker_id: str) -> bool:
        raise NotImplementedError

    def stats(self) -> dict[str, int]:
        raise NotImplementedError


class BlockingHandler:
    """Holds each job until `release` is set, so slots stay busy."""

    def __init__(self, *, error: BaseException | None = None) -> None:
        self.release = threading.Event()
        self.handled: list[Job] = []
        self.started = threading.Semaphore(0)
        self._error = error

    def handle(self, job: Job) -> None:
        self.handled.append(job)
        self.started.release()
        self.release.wait(10)
        if self._error is not None:
            raise self._error


def _worker(queue: FakeQueue, handler: BlockingHandler, **settings: Any) -> Worker:
    return Worker(queue, {TOPIC: handler}, _settings(**settings))


def test_claims_at_most_the_free_slots() -> None:
    queue = FakeQueue(available=5)
    handler = BlockingHandler()
    worker = _worker(queue, handler, worker_concurrency=2)

    assert worker.run_once() == 2
    assert handler.started.acquire(timeout=5)
    assert handler.started.acquire(timeout=5)
    assert worker.run_once() == 0  # both slots busy: no claim at all

    handler.release.set()
    worker.drain(timeout_s=5)
    assert worker.run_once() == 2

    handler.release.set()
    worker.drain(timeout_s=5)
    assert queue.limits == [2, 2]
    worker.close()


def test_one_free_slot_claims_one() -> None:
    queue = FakeQueue(available=5)
    handler = BlockingHandler()
    worker = _worker(queue, handler, worker_concurrency=3)
    queue.available = 2

    worker.run_once()
    assert handler.started.acquire(timeout=5)
    queue.available = 5
    worker.run_once()

    assert queue.limits == [3, 1]
    handler.release.set()
    worker.close()


def test_only_the_configured_topic_is_claimed() -> None:
    queue = FakeQueue()
    worker = _worker(queue, BlockingHandler())

    worker.run_once()

    assert queue.topics == [TOPIC]
    worker.close()


def test_topic_without_a_handler_is_a_startup_error() -> None:
    with pytest.raises(WorkerSettingsError, match="some_other_topic"):
        Worker(FakeQueue(), {TOPIC: BlockingHandler()}, _settings(worker_topic="some_other_topic"))


def test_handler_crash_is_logged_and_the_worker_survives(
    caplog: pytest.LogCaptureFixture,
) -> None:
    queue = FakeQueue(available=1)
    handler = BlockingHandler(error=RuntimeError("boom"))
    handler.release.set()
    worker = _worker(queue, handler)

    with caplog.at_level(logging.ERROR):
        worker.run_once()
        worker.drain(timeout_s=5)

    assert "boom" in caplog.text
    queue.available = 1
    assert worker.run_once() == 1
    worker.close()


def test_database_error_during_a_poll_is_logged_and_the_loop_continues(
    caplog: pytest.LogCaptureFixture,
) -> None:
    queue = FakeQueue(fail_polls=1)
    worker = _worker(queue, BlockingHandler())

    def stop_on_second_poll() -> None:
        if len(queue.limits) >= 2:
            worker.stop()

    queue.on_claim = stop_on_second_poll

    with caplog.at_level(logging.ERROR):
        worker.run()

    assert len(queue.limits) == 2
    assert "Poll failed" in caplog.text


def test_stop_before_run_returns_without_polling() -> None:
    queue = FakeQueue()
    worker = _worker(queue, BlockingHandler())
    worker.stop()

    worker.run()

    assert queue.limits == []


def test_stop_during_iteration_ends_the_loop_without_waiting() -> None:
    queue = FakeQueue()
    worker = _worker(queue, BlockingHandler(), queue_poll_interval_s=LONG_POLL_INTERVAL_S)
    queue.on_claim = worker.stop

    worker.run()

    assert len(queue.limits) == 1


def test_run_waits_for_in_flight_jobs_before_returning() -> None:
    queue = FakeQueue(available=1)
    handler = BlockingHandler()
    worker = _worker(queue, handler)

    def stop_once_started() -> None:
        if queue.available == 0:
            assert handler.started.acquire(timeout=5)
            worker.stop()
            threading.Timer(0.05, handler.release.set).start()

    queue.on_claim = stop_once_started

    worker.run()

    assert len(handler.handled) == 1
    assert worker.in_flight == 0


@pytest.fixture
def restore_signal_handlers() -> Iterator[None]:
    saved = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    yield
    for sig, handler in saved.items():
        signal.signal(sig, handler)


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
def test_signal_sets_the_stop_flag(sig: signal.Signals, restore_signal_handlers: None) -> None:
    worker = _worker(FakeQueue(), BlockingHandler())
    install_signal_handlers(worker)

    handler = signal.getsignal(sig)
    assert callable(handler)
    handler(sig, None)

    assert worker.stopped
    worker.close()


def test_main_exits_with_a_clear_error_without_a_key(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from app.worker import main as worker_main

    monkeypatch.setattr(worker_main, "get_settings", lambda: _settings(gemini_api_key=None))
    monkeypatch.setattr(logging, "basicConfig", lambda **kwargs: None)

    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as caught:
        worker_main.main()

    assert caught.value.code == worker_main.EXIT_SETTINGS_ERROR
    assert "GEMINI_API_KEY" in caplog.text
