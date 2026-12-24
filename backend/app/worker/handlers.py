"""Queue job handlers. Each maps one job to exactly one queue call (or none, when the lease
was lost and another worker owns the job)."""

import logging
import threading
import uuid
from typing import Protocol

from app.domain.enums import ExtractionErrorCode
from app.managers.extraction_manager import ExtractionOutcome, ExtractionResult
from app.queue.base import Job, Queue
from app.worker.lease import LeaseKeeper

logger = logging.getLogger(__name__)

_COMPLETED = frozenset(
    {
        ExtractionOutcome.SUCCEEDED,
        ExtractionOutcome.ALREADY_DONE,
        ExtractionOutcome.SKIPPED_DELETED,
    }
)


class ReportProcessor(Protocol):
    def process(
        self,
        report_id: uuid.UUID,
        *,
        attempt: int,
        max_attempts: int,
        lease_lost: threading.Event,
    ) -> ExtractionResult: ...

    def place_unclassified(self, report_id: uuid.UUID) -> uuid.UUID | None: ...


class InvalidPayload(ValueError):
    pass


def parse_report_id(payload: object) -> uuid.UUID:
    """The payload is exactly {"report_id": "<uuid>"} (contracts R12)."""
    if not isinstance(payload, dict) or set(payload) != {"report_id"}:
        raise InvalidPayload(f'expected exactly {{"report_id": "<uuid>"}}, got {payload!r}')
    raw = payload["report_id"]
    if not isinstance(raw, str):
        raise InvalidPayload(f"report_id must be a UUID string, got {raw!r}")
    try:
        return uuid.UUID(raw)
    except ValueError as err:
        raise InvalidPayload(f"report_id is not a UUID: {raw!r}") from err


def readable_report_id(payload: object) -> uuid.UUID | None:
    """The report ID in a payload that is otherwise invalid, if one can be read."""
    if not isinstance(payload, dict):
        return None
    raw = payload.get("report_id")
    if not isinstance(raw, str):
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


class ExtractReportHandler:
    def __init__(
        self,
        manager: ReportProcessor,
        queue: Queue,
        *,
        worker_id: str,
        heartbeat_interval_s: float,
    ) -> None:
        self._manager = manager
        self._queue = queue
        self._worker_id = worker_id
        self._heartbeat_interval_s = heartbeat_interval_s

    def handle(self, job: Job) -> None:
        try:
            report_id = parse_report_id(job.payload)
        except InvalidPayload as err:
            readable = readable_report_id(job.payload)
            if readable is not None:
                self._place_if_final(job, readable)
            self._fail(job, f"{ExtractionErrorCode.INVALID_PAYLOAD}: {err}")
            return
        keeper = LeaseKeeper(
            lambda: self._queue.heartbeat(job.id, self._worker_id),
            interval_s=self._heartbeat_interval_s,
        )
        try:
            with keeper:
                result = self._manager.process(
                    report_id,
                    attempt=job.attempts,
                    max_attempts=job.max_attempts,
                    lease_lost=keeper.lost,
                )
        except Exception as err:
            if keeper.lost.is_set():
                logger.exception(
                    "Job %s (report %s) crashed after losing its lease; another worker owns it now",
                    job.id,
                    report_id,
                )
                return
            logger.exception("Job %s (report %s) crashed", job.id, report_id)
            self._place_if_final(job, report_id)
            self._fail(job, f"{type(err).__name__}: {err}")
            return
        if keeper.lost.is_set() and result.outcome is not ExtractionOutcome.LEASE_LOST:
            # Lost after the manager's last check: another worker owns the job, so settling
            # it here could undo that worker's result. Whatever was committed is idempotent.
            logger.warning(
                "Job %s (report %s) lost its lease after finishing (%s); leaving it to the "
                "worker that reclaimed it",
                job.id,
                report_id,
                result.outcome,
            )
            return
        self._finish(job, report_id, result)

    def _finish(self, job: Job, report_id: uuid.UUID, result: ExtractionResult) -> None:
        if result.outcome in _COMPLETED:
            logger.info("Job %s (report %s): %s", job.id, report_id, result.outcome)
            self._queue.complete(job.id, self._worker_id)
        elif result.outcome is ExtractionOutcome.FAILED and result.ends_job:
            # Retrying can't fix a rejected key and would only spend quota and attempts.
            logger.error(
                "Job %s (report %s) failed without retrying: the model provider rejected the "
                "API key, so the report is placed unclassified. Fix GEMINI_API_KEY and restart "
                "the worker. %s",
                job.id,
                report_id,
                result.queue_error,
            )
            self._queue.fail(job.id, self._worker_id, result.queue_error, final=True)
        elif result.outcome is ExtractionOutcome.FAILED:
            logger.warning(
                "Job %s (report %s) attempt %d of %d failed: %s",
                job.id,
                report_id,
                job.attempts,
                job.max_attempts,
                result.queue_error,
            )
            self._fail(job, result.queue_error)
        elif result.outcome is ExtractionOutcome.LEASE_LOST:
            logger.warning("Job %s lost its lease; another worker owns it now", job.id)
        elif result.deferred_until is not None:
            reason = f"DEFERRED ({result.pause_reason}) until {result.deferred_until.isoformat()}"
            logger.info("Job %s (report %s): %s", job.id, report_id, reason)
            self._queue.defer(job.id, self._worker_id, result.deferred_until, reason)
        else:
            self._fail(job, f"{result.outcome}: no time to resume at")

    def _place_if_final(self, job: Job, report_id: uuid.UUID) -> None:
        """On the last attempt, place the report unclassified so it never vanishes."""
        if job.attempts < job.max_attempts:
            return
        try:
            incident_id = self._manager.place_unclassified(report_id)
        except Exception:
            # The job still fails below; the error is logged, never swallowed.
            logger.exception("Job %s: could not place report %s unclassified", job.id, report_id)
            return
        logger.warning(
            "Job %s: final attempt crashed; report %s placed unclassified in incident %s",
            job.id,
            report_id,
            incident_id,
        )

    def _fail(self, job: Job, error: str) -> None:
        self._queue.fail(job.id, self._worker_id, error)
