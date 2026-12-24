"""The lease keeper against the real Postgres queue, with a 1 s lease.

A slow job keeps its lease and completes once; a worker whose keeper stops (killed or
stalled) loses the job to another worker and can no longer settle it.
"""

import threading
import uuid
from datetime import datetime
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import JobStatus
from app.managers.extraction_manager import ExtractionOutcome, ExtractionResult
from app.queue.base import Job
from app.queue.postgres import PostgresQueue
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.worker.handlers import ExtractReportHandler
from app.worker.lease import heartbeat_interval_s
from tests.test_queue_complete_fail import load

LEASE_S = 1
# Long enough to outlive the lease twice over; the waits below end as soon as they can.
SLOW_JOB_S = LEASE_S * 2.5
WAIT_S = 10.0


@pytest.fixture
def queue(session_factory: sessionmaker[Session]) -> PostgresQueue:
    return PostgresQueue(session_factory, Settings(_env_file=None, queue_lease_s=LEASE_S))


def _add_job(queue: PostgresQueue, session_factory: sessionmaker[Session]) -> uuid.UUID:
    with session_factory() as session:
        job_id = queue.enqueue(
            session, EXTRACT_REPORT_TOPIC, {"report_id": str(uuid.uuid4())}, str(uuid.uuid4())
        )
        session.commit()
    return job_id


class SlowManager:
    """Takes `seconds`, watching the lease, then reports `outcome` (or LEASE_LOST)."""

    def __init__(self, seconds: float, outcome: ExtractionOutcome) -> None:
        self._seconds = seconds
        self._outcome = outcome
        self.started = threading.Event()
        self.release = threading.Event()
        self.saw_lease_lost = False

    def process(
        self,
        report_id: uuid.UUID,
        *,
        attempt: int,
        max_attempts: int,
        lease_lost: threading.Event,
    ) -> ExtractionResult:
        self.started.set()
        self.release.wait(self._seconds)
        if lease_lost.is_set():
            self.saw_lease_lost = True
            return ExtractionResult(outcome=ExtractionOutcome.LEASE_LOST)
        return ExtractionResult(outcome=self._outcome)

    def place_unclassified(self, report_id: uuid.UUID) -> uuid.UUID | None:
        raise AssertionError("not expected")


class StallableQueue:
    """The real queue, but heartbeats block while `stalled` is clear: a frozen worker."""

    def __init__(self, inner: PostgresQueue) -> None:
        self._inner = inner
        self.running = threading.Event()
        self.running.set()
        self.refused = threading.Event()
        self.completes: list[uuid.UUID] = []
        self.fails: list[uuid.UUID] = []

    def enqueue(
        self, session: Session, topic: str, payload: dict[str, Any], dedupe_key: str
    ) -> uuid.UUID:
        return self._inner.enqueue(session, topic, payload, dedupe_key)

    def claim(self, topic: str, worker_id: str, limit: int) -> list[Job]:
        return self._inner.claim(topic, worker_id, limit)

    def complete(self, job_id: uuid.UUID, worker_id: str) -> None:
        self.completes.append(job_id)
        self._inner.complete(job_id, worker_id)

    def fail(self, job_id: uuid.UUID, worker_id: str, error: str, *, final: bool = False) -> None:
        self.fails.append(job_id)
        self._inner.fail(job_id, worker_id, error, final=final)

    def defer(self, job_id: uuid.UUID, worker_id: str, run_at: datetime, reason: str) -> None:
        self._inner.defer(job_id, worker_id, run_at, reason)

    def heartbeat(self, job_id: uuid.UUID, worker_id: str) -> bool:
        self.running.wait()
        held = self._inner.heartbeat(job_id, worker_id)
        if not held:
            self.refused.set()
        return held

    def stats(self) -> dict[str, int]:
        return self._inner.stats()


def _handler(manager: SlowManager, queue: Any, worker_id: str) -> ExtractReportHandler:
    return ExtractReportHandler(
        manager, queue, worker_id=worker_id, heartbeat_interval_s=heartbeat_interval_s(LEASE_S)
    )


def test_a_job_slower_than_the_lease_keeps_it_and_completes_once(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = _add_job(queue, session_factory)
    [job] = queue.claim(EXTRACT_REPORT_TOPIC, "worker-a", 1)
    manager = SlowManager(SLOW_JOB_S, ExtractionOutcome.SUCCEEDED)
    recording = StallableQueue(queue)
    thread = threading.Thread(target=_handler(manager, recording, "worker-a").handle, args=(job,))

    thread.start()
    assert manager.started.wait(WAIT_S)
    # Past the original lease, another worker still finds nothing to claim.
    threading.Event().wait(LEASE_S * 1.5)
    assert queue.claim(EXTRACT_REPORT_TOPIC, "worker-b", 1) == []
    thread.join(WAIT_S)

    row = load(session_factory, job_id)
    assert row.status == JobStatus.DONE
    assert row.attempts == 1
    assert row.locked_by == "worker-a"
    assert recording.completes == [job_id]
    assert not manager.saw_lease_lost


class WaitsForLeaseLoss(SlowManager):
    """Runs until the keeper reports the lease lost, as a manager's next check would."""

    def process(
        self,
        report_id: uuid.UUID,
        *,
        attempt: int,
        max_attempts: int,
        lease_lost: threading.Event,
    ) -> ExtractionResult:
        self.started.set()
        self.saw_lease_lost = lease_lost.wait(WAIT_S)
        return ExtractionResult(
            outcome=ExtractionOutcome.LEASE_LOST if self.saw_lease_lost else self._outcome
        )


def _stall_until_reclaimed(
    manager: SlowManager, queue: PostgresQueue, job: Job
) -> tuple[StallableQueue, Job]:
    """Runs worker A's handler with its heartbeats frozen until worker B reclaims the job."""
    stalled = StallableQueue(queue)
    stalled.running.clear()
    thread = threading.Thread(target=_handler(manager, stalled, "worker-a").handle, args=(job,))
    thread.start()
    assert manager.started.wait(WAIT_S)
    threading.Event().wait(LEASE_S * 1.5)
    [reclaimed] = queue.claim(EXTRACT_REPORT_TOPIC, "worker-b", 1)
    # Worker A wakes up: its next heartbeat finds the job gone.
    stalled.running.set()
    manager.release.set()
    thread.join(WAIT_S)
    assert not thread.is_alive()
    return stalled, reclaimed


def _assert_held_by_worker_b(session_factory: sessionmaker[Session], job_id: uuid.UUID) -> None:
    row = load(session_factory, job_id)
    assert row.status == JobStatus.PROCESSING
    assert row.locked_by == "worker-b"
    assert row.attempts == 2


def test_a_stalled_worker_sees_the_lease_lost_and_settles_nothing(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = _add_job(queue, session_factory)
    [job] = queue.claim(EXTRACT_REPORT_TOPIC, "worker-a", 1)
    manager = WaitsForLeaseLoss(0, ExtractionOutcome.SUCCEEDED)

    stalled, reclaimed = _stall_until_reclaimed(manager, queue, job)

    assert reclaimed.id == job_id
    assert manager.saw_lease_lost
    assert stalled.completes == stalled.fails == []
    _assert_held_by_worker_b(session_factory, job_id)


def test_a_result_that_arrives_after_the_lease_was_lost_settles_nothing(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = _add_job(queue, session_factory)
    [job] = queue.claim(EXTRACT_REPORT_TOPIC, "worker-a", 1)
    # Checks the lease once it's released and, finding it lost, reports LEASE_LOST.
    manager = SlowManager(WAIT_S, ExtractionOutcome.SUCCEEDED)
    stalled = StallableQueue(queue)
    stalled.running.clear()
    thread = threading.Thread(target=_handler(manager, stalled, "worker-a").handle, args=(job,))
    thread.start()
    assert manager.started.wait(WAIT_S)
    threading.Event().wait(LEASE_S * 1.5)
    queue.claim(EXTRACT_REPORT_TOPIC, "worker-b", 1)
    stalled.running.set()
    # Only once the keeper's heartbeat has been refused does the manager return.
    assert stalled.refused.wait(WAIT_S)
    manager.release.set()
    thread.join(WAIT_S)

    assert stalled.completes == stalled.fails == []
    _assert_held_by_worker_b(session_factory, job_id)


class IgnoresLeaseLoss(SlowManager):
    """Made its last lease check before the loss: it returns SUCCEEDED even though the
    keeper has already set `lease_lost`, so only the handler's own guard stops a settle."""

    def process(
        self,
        report_id: uuid.UUID,
        *,
        attempt: int,
        max_attempts: int,
        lease_lost: threading.Event,
    ) -> ExtractionResult:
        self.started.set()
        # Waits for the loss only so the test is deterministic; the outcome ignores it.
        self.saw_lease_lost = lease_lost.wait(WAIT_S)
        return ExtractionResult(outcome=ExtractionOutcome.SUCCEEDED)


def test_a_success_returned_after_the_lease_was_lost_settles_nothing(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = _add_job(queue, session_factory)
    [job] = queue.claim(EXTRACT_REPORT_TOPIC, "worker-a", 1)
    manager = IgnoresLeaseLoss(0, ExtractionOutcome.SUCCEEDED)

    stalled, reclaimed = _stall_until_reclaimed(manager, queue, job)

    assert reclaimed.id == job_id
    assert manager.saw_lease_lost
    assert stalled.completes == stalled.fails == []
    _assert_held_by_worker_b(session_factory, job_id)


def test_a_killed_worker_loses_the_lease_and_its_late_complete_is_ignored(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = _add_job(queue, session_factory)
    [job] = queue.claim(EXTRACT_REPORT_TOPIC, "worker-a", 1)
    # Worker A dies right after claiming: no keeper runs, so nothing renews the lease.
    threading.Event().wait(LEASE_S * 1.5)

    [reclaimed] = queue.claim(EXTRACT_REPORT_TOPIC, "worker-b", 1)
    assert queue.heartbeat(job.id, "worker-a") is False
    queue.complete(job.id, "worker-a")

    assert reclaimed.id == job_id
    row = load(session_factory, job_id)
    assert row.status == JobStatus.PROCESSING
    assert row.locked_by == "worker-b"


def test_a_crash_after_the_lease_was_lost_makes_no_queue_call(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    job_id = _add_job(queue, session_factory)
    [job] = queue.claim(EXTRACT_REPORT_TOPIC, "worker-a", 1)
    stalled = StallableQueue(queue)
    stalled.running.clear()

    class CrashingManager(SlowManager):
        def process(
            self,
            report_id: uuid.UUID,
            *,
            attempt: int,
            max_attempts: int,
            lease_lost: threading.Event,
        ) -> ExtractionResult:
            self.started.set()
            assert lease_lost.wait(WAIT_S)
            raise RuntimeError("database went away")

    manager = CrashingManager(0, ExtractionOutcome.SUCCEEDED)
    thread = threading.Thread(target=_handler(manager, stalled, "worker-a").handle, args=(job,))
    thread.start()
    assert manager.started.wait(WAIT_S)
    threading.Event().wait(LEASE_S * 1.5)
    queue.claim(EXTRACT_REPORT_TOPIC, "worker-b", 1)
    stalled.running.set()
    thread.join(WAIT_S)

    assert stalled.fails == []
    assert load(session_factory, job_id).locked_by == "worker-b"
