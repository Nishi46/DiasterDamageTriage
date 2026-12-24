import logging
import threading
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.domain.enums import ExtractionErrorCode, ExtractionPauseReason, JobStatus
from app.managers.extraction_manager import ExtractionOutcome, ExtractionResult
from app.queue.base import Job
from app.worker.handlers import ExtractReportHandler

WORKER_ID = "worker-test"
# Never reached: these handlers finish at once, and the keeper stops on exit.
HEARTBEAT_INTERVAL_S = 3600.0


class RecordingQueue:
    def __init__(self) -> None:
        self.calls: list[tuple[str, uuid.UUID, str, str | None]] = []
        self.final_fails: list[uuid.UUID] = []
        self.deferred_until: list[datetime] = []

    def enqueue(
        self, session: Session, topic: str, payload: dict[str, Any], dedupe_key: str
    ) -> uuid.UUID:
        raise NotImplementedError

    def claim(self, topic: str, worker_id: str, limit: int) -> list[Job]:
        raise NotImplementedError

    def complete(self, job_id: uuid.UUID, worker_id: str) -> None:
        self.calls.append(("complete", job_id, worker_id, None))

    def fail(self, job_id: uuid.UUID, worker_id: str, error: str, *, final: bool = False) -> None:
        self.calls.append(("fail", job_id, worker_id, error))
        if final:
            self.final_fails.append(job_id)

    def defer(self, job_id: uuid.UUID, worker_id: str, run_at: datetime, reason: str) -> None:
        self.calls.append(("defer", job_id, worker_id, reason))
        self.deferred_until.append(run_at)

    def heartbeat(self, job_id: uuid.UUID, worker_id: str) -> bool:
        self.calls.append(("heartbeat", job_id, worker_id, None))
        return True

    def stats(self) -> dict[str, int]:
        raise NotImplementedError


class ScriptedManager:
    def __init__(
        self,
        result: ExtractionResult | BaseException,
        *,
        placement: uuid.UUID | BaseException | None = None,
    ) -> None:
        self._result = result
        self._placement = placement
        self.calls: list[dict[str, Any]] = []
        self.placed: list[uuid.UUID] = []

    def place_unclassified(self, report_id: uuid.UUID) -> uuid.UUID | None:
        self.placed.append(report_id)
        if isinstance(self._placement, BaseException):
            raise self._placement
        return self._placement

    def process(
        self,
        report_id: uuid.UUID,
        *,
        attempt: int,
        max_attempts: int,
        lease_lost: threading.Event,
    ) -> ExtractionResult:
        self.calls.append(
            {"report_id": report_id, "attempt": attempt, "max_attempts": max_attempts}
        )
        if isinstance(self._result, BaseException):
            raise self._result
        return self._result


def _job(payload: dict[str, Any], *, attempts: int = 2, max_attempts: int = 5) -> Job:
    return Job(
        id=uuid.uuid4(),
        topic="extract_report",
        payload=payload,
        dedupe_key="k",
        status=JobStatus.PROCESSING,
        attempts=attempts,
        max_attempts=max_attempts,
        run_at=datetime.now(UTC),
        locked_until=datetime.now(UTC),
        locked_by=WORKER_ID,
    )


def _handle(
    result: ExtractionResult | BaseException,
    payload: dict[str, Any] | None = None,
    *,
    attempts: int = 2,
    placement: uuid.UUID | BaseException | None = None,
) -> tuple[RecordingQueue, ScriptedManager, Job]:
    queue = RecordingQueue()
    manager = ScriptedManager(result, placement=placement)
    job = _job(
        payload if payload is not None else {"report_id": str(uuid.uuid4())},
        attempts=attempts,
    )
    ExtractReportHandler(
        manager, queue, worker_id=WORKER_ID, heartbeat_interval_s=HEARTBEAT_INTERVAL_S
    ).handle(job)
    return queue, manager, job


@pytest.mark.parametrize(
    "outcome",
    [
        ExtractionOutcome.SUCCEEDED,
        ExtractionOutcome.ALREADY_DONE,
        ExtractionOutcome.SKIPPED_DELETED,
    ],
)
def test_finished_outcomes_complete_the_job(outcome: ExtractionOutcome) -> None:
    queue, _, job = _handle(ExtractionResult(outcome=outcome))

    assert queue.calls == [("complete", job.id, WORKER_ID, None)]


def test_manager_gets_the_report_and_attempt_numbers() -> None:
    report_id = uuid.uuid4()

    _, manager, _ = _handle(
        ExtractionResult(outcome=ExtractionOutcome.SUCCEEDED), {"report_id": str(report_id)}
    )

    assert manager.calls == [{"report_id": report_id, "attempt": 2, "max_attempts": 5}]


def test_failed_outcome_fails_with_code_and_message() -> None:
    result = ExtractionResult(
        outcome=ExtractionOutcome.FAILED,
        error_code=ExtractionErrorCode.INVALID_OUTPUT,
        error_message="bad json twice",
    )

    queue, _, job = _handle(result)

    assert queue.calls == [("fail", job.id, WORKER_ID, "INVALID_OUTPUT: bad json twice")]


def test_missing_report_fails_with_report_not_found() -> None:
    result = ExtractionResult(
        outcome=ExtractionOutcome.FAILED,
        error_code=ExtractionErrorCode.REPORT_NOT_FOUND,
        error_message="report x does not exist",
    )

    queue, _, _ = _handle(result)

    error = queue.calls[0][3]
    assert error is not None
    assert error.startswith("REPORT_NOT_FOUND: ")


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"report_id": "not-a-uuid"},
        {"report_id": 42},
        {"report_id": str(uuid.uuid4()), "extra": "no"},
    ],
)
def test_bad_payload_fails_with_invalid_payload(payload: dict[str, Any]) -> None:
    queue, manager, job = _handle(ExtractionResult(outcome=ExtractionOutcome.SUCCEEDED), payload)

    assert manager.calls == []
    [(kind, job_id, _, error)] = queue.calls
    assert (kind, job_id) == ("fail", job.id)
    assert error is not None
    assert error.startswith("INVALID_PAYLOAD: ")


def test_lease_lost_makes_no_queue_call() -> None:
    queue, _, _ = _handle(ExtractionResult(outcome=ExtractionOutcome.LEASE_LOST))

    assert queue.calls == []


def test_unexpected_exception_fails_with_its_class_name() -> None:
    queue, _, job = _handle(RuntimeError("database went away"))

    [(kind, job_id, _, error)] = queue.calls
    assert (kind, job_id) == ("fail", job.id)
    assert error is not None
    assert error.startswith("RuntimeError: ")
    assert "database went away" in error


def test_deferred_outcome_defers_the_job_until_the_pause_ends() -> None:
    until = datetime(2026, 12, 24, tzinfo=UTC)

    queue, _, job = _handle(
        ExtractionResult(
            outcome=ExtractionOutcome.DEFERRED,
            deferred_until=until,
            pause_reason=ExtractionPauseReason.DAILY_BUDGET,
        )
    )

    [(kind, job_id, worker_id, reason)] = queue.calls
    assert (kind, job_id, worker_id) == ("defer", job.id, WORKER_ID)
    assert queue.deferred_until == [until]
    assert reason is not None
    assert "daily_budget" in reason
    assert "2026-12-24T00:00:00+00:00" in reason


def test_deferred_without_a_time_fails_the_attempt_instead() -> None:
    # Can't happen from the manager, but a DEFERRED with nowhere to go must not be lost.
    queue, _, _ = _handle(ExtractionResult(outcome=ExtractionOutcome.DEFERRED))

    assert queue.calls[0][0] == "fail"
    assert queue.final_fails == []


def test_ordinary_failures_leave_retries_to_the_queue() -> None:
    queue, _, _ = _handle(
        ExtractionResult(
            outcome=ExtractionOutcome.FAILED,
            error_code=ExtractionErrorCode.INVALID_OUTPUT,
            error_message="bad json twice",
        )
    )

    assert queue.final_fails == []


def test_rejected_key_fails_the_job_at_once_and_says_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    result = ExtractionResult(
        outcome=ExtractionOutcome.FAILED,
        error_code=ExtractionErrorCode.MODEL_AUTH_REJECTED,
        error_message="Gemini 403 PERMISSION_DENIED: key reported as leaked",
    )

    with caplog.at_level(logging.ERROR):
        queue, _, job = _handle(result, attempts=1)

    assert queue.final_fails == [job.id]
    assert queue.calls == [
        (
            "fail",
            job.id,
            WORKER_ID,
            "MODEL_AUTH_REJECTED: Gemini 403 PERMISSION_DENIED: key reported as leaked",
        )
    ]
    [record] = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert "GEMINI_API_KEY" in record.getMessage()
    assert "without retrying" in record.getMessage()


def test_crash_before_the_last_attempt_does_not_place() -> None:
    queue, manager, _ = _handle(RuntimeError("blip"), attempts=4)

    assert manager.placed == []
    assert queue.calls[0][0] == "fail"


def test_crash_on_the_last_attempt_places_then_fails() -> None:
    report_id = uuid.uuid4()

    queue, manager, job = _handle(
        RuntimeError("blip"), {"report_id": str(report_id)}, attempts=5, placement=uuid.uuid4()
    )

    assert manager.placed == [report_id]
    assert [call[:2] for call in queue.calls] == [("fail", job.id)]


def test_a_failed_placement_still_fails_the_job(caplog: pytest.LogCaptureFixture) -> None:
    queue, manager, job = _handle(
        RuntimeError("blip"), attempts=5, placement=RuntimeError("still down")
    )

    assert len(manager.placed) == 1
    assert [call[:2] for call in queue.calls] == [("fail", job.id)]
    assert "could not place report" in caplog.text


def test_unreadable_payload_on_the_last_attempt_places_nothing() -> None:
    queue, manager, _ = _handle(
        ExtractionResult(outcome=ExtractionOutcome.SUCCEEDED), {"report_id": 42}, attempts=5
    )

    assert manager.placed == []
    assert queue.calls[0][0] == "fail"
