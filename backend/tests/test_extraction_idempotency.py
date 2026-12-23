"""A report can be delivered more than once; it must be extracted and placed once."""

import threading
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.placement import PlacementResult
from app.extraction.providers.base import ModelRequest
from app.managers.extraction_manager import ExtractionOutcome
from app.models.incidents import Incident, IncidentEvent, IncidentReport
from app.models.queue_jobs import QueueJob
from app.models.reports import ReportExtraction
from app.queue.postgres import PostgresQueue
from app.queue.topics import EXTRACT_REPORT_TOPIC
from tests.extraction.fakes import VALID_OUTPUT, FakeVisionModel
from tests.extraction.harness import Harness, default_pipeline, make_harness

SUCCEEDED = ReportExtraction.status == "succeeded"
ACTIVE_LINK = IncidentReport.deleted_at.is_(None)


def _assert_once(harness: Harness) -> None:
    assert harness.count(ReportExtraction, SUCCEEDED) == 1
    assert harness.count(IncidentReport, ACTIVE_LINK) == 1
    assert harness.count(Incident) == 1


def test_delivered_twice(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory)
    report_id = harness.add_report()

    first = harness.process(report_id)
    second = harness.process(report_id)

    assert first.outcome is ExtractionOutcome.SUCCEEDED
    assert second.outcome is ExtractionOutcome.ALREADY_DONE
    assert len(harness.model.calls) == 1
    _assert_once(harness)


def test_crash_between_commit_and_complete(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory)
    queue = PostgresQueue(session_factory, Settings(_env_file=None))
    report_id = harness.add_report()
    with session_factory() as session:
        queue.enqueue(session, EXTRACT_REPORT_TOPIC, {"report_id": str(report_id)}, str(report_id))
        session.commit()
    [job] = queue.claim(EXTRACT_REPORT_TOPIC, "worker-a", 1)
    harness.process(report_id, attempt=job.attempts, max_attempts=job.max_attempts)
    # The worker dies before queue.complete(); its lease runs out.
    with session_factory() as session:
        session.execute(update(QueueJob).values(locked_until=func.now() - timedelta(seconds=1)))
        session.commit()

    [again] = queue.claim(EXTRACT_REPORT_TOPIC, "worker-b", 1)
    result = harness.process(report_id, attempt=again.attempts, max_attempts=again.max_attempts)

    assert again.id == job.id
    assert result.outcome is ExtractionOutcome.ALREADY_DONE
    assert len(harness.model.calls) == 1
    _assert_once(harness)


class CrashOncePipeline:
    def __init__(self) -> None:
        self.crashed = False
        self._inner = default_pipeline()

    def place_report(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult:
        if not self.crashed:
            self.crashed = True
            raise RuntimeError("worker killed mid-transaction")
        return self._inner.place_report(session, report_id, extraction_id)


def test_crash_before_commit_reruns_model_once(session_factory: sessionmaker[Session]) -> None:
    pipeline = CrashOncePipeline()
    harness = make_harness(session_factory, pipeline=pipeline)
    report_id = harness.add_report()

    with pytest.raises(RuntimeError, match="killed"):
        harness.process(report_id)
    assert harness.count(ReportExtraction) == 0

    result = harness.process(report_id)

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    assert len(harness.model.calls) == 2
    _assert_once(harness)


def test_two_workers_one_extraction_one_link(session_factory: sessionmaker[Session]) -> None:
    barrier = threading.Barrier(2, timeout=10)

    def answer_together(request: ModelRequest) -> str:
        # Both runs have passed the cache check before either can persist.
        barrier.wait()
        return FakeVisionModel([VALID_OUTPUT]).generate(request).text

    harnesses = [
        make_harness(session_factory, model=FakeVisionModel([answer_together])) for _ in range(2)
    ]
    report_id = harnesses[0].add_report()
    outcomes: list[ExtractionOutcome] = []
    errors: list[BaseException] = []

    def run(harness: Harness) -> None:
        try:
            outcomes.append(harness.process(report_id).outcome)
        except BaseException as err:
            errors.append(err)

    threads = [threading.Thread(target=run, args=(h,)) for h in harnesses]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == []
    assert sorted(outcomes) == sorted([ExtractionOutcome.SUCCEEDED, ExtractionOutcome.ALREADY_DONE])
    _assert_once(harnesses[0])
    assert harnesses[0].count(IncidentEvent) == 1


def test_lease_lost_mid_run_writes_nothing(session_factory: sessionmaker[Session]) -> None:
    lease_lost = threading.Event()

    def lose_lease(request: ModelRequest) -> str:
        lease_lost.set()
        return FakeVisionModel([VALID_OUTPUT]).generate(request).text

    harness = make_harness(session_factory, model=FakeVisionModel([lose_lease]))
    harness.lease_lost = lease_lost
    report_id = harness.add_report()

    result = harness.process(report_id)

    assert result.outcome is ExtractionOutcome.LEASE_LOST
    assert harness.count(ReportExtraction) == 0
    assert harness.count(Incident) == 0


def test_lease_lost_before_a_failure_writes_no_failed_row(
    session_factory: sessionmaker[Session],
) -> None:
    lease_lost = threading.Event()

    def lose_lease(request: ModelRequest) -> str:
        lease_lost.set()
        return "{bad"

    harness = make_harness(session_factory, model=FakeVisionModel([lose_lease, "{bad"]))
    harness.lease_lost = lease_lost

    result = harness.process(harness.add_report(), attempt=5, max_attempts=5)

    assert result.outcome is ExtractionOutcome.LEASE_LOST
    assert harness.count(ReportExtraction) == 0
    assert harness.count(Incident) == 0


def test_embedding_model_change_does_not_reuse(session_factory: sessionmaker[Session]) -> None:
    old = make_harness(session_factory, embedding_model="gemini-embedding-001")
    first = old.add_report(content_hash="same")
    old.process(first)
    new = make_harness(session_factory, embedding_model="gemini-embedding-002")
    second = new.add_report(content_hash="same")

    result = new.process(second)

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    assert len(new.model.calls) == 1
    assert new.embedder.calls
    assert (
        new.count(ReportExtraction, ReportExtraction.embedding_model == "gemini-embedding-002") == 1
    )
    assert new.count(ReportExtraction, ReportExtraction.source_extraction_id.is_not(None)) == 0


class CheckViolationPipeline:
    """Places the report, then breaks a CHECK constraint inside the same transaction."""

    def __init__(self) -> None:
        self._inner = default_pipeline()

    def place_report(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult:
        placement = self._inner.place_report(session, report_id, extraction_id)
        session.execute(
            update(ReportExtraction)
            .where(ReportExtraction.report_id == report_id)
            .values(gemini_calls=-1)
        )
        session.flush()
        return placement


def test_a_check_violation_on_success_is_not_already_done(
    session_factory: sessionmaker[Session],
) -> None:
    harness = make_harness(session_factory, pipeline=CheckViolationPipeline())
    report_id = harness.add_report()

    with pytest.raises(IntegrityError, match="ck_report_extractions_gemini_calls"):
        harness.process(report_id)

    assert harness.count(ReportExtraction) == 0
    assert harness.count(Incident) == 0


def test_a_check_violation_on_the_final_failure_is_not_already_done(
    session_factory: sessionmaker[Session],
) -> None:
    harness = make_harness(
        session_factory,
        model=FakeVisionModel(["{bad", "{bad"]),
        pipeline=CheckViolationPipeline(),
    )
    report_id = harness.add_report()

    with pytest.raises(IntegrityError, match="ck_report_extractions_gemini_calls"):
        harness.process(report_id, attempt=5, max_attempts=5)

    assert harness.count(ReportExtraction) == 0
    assert harness.count(Incident) == 0
