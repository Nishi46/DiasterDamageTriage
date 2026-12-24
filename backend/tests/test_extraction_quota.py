"""Quota protection in the manager: a rejected key ends the job, a spent budget defers it."""

import dataclasses
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import ExtractionErrorCode, ExtractionPauseReason, ExtractionStatus
from app.domain.extraction_pause import NOT_PAUSED, ExtractionPause
from app.extraction.budget import RATE_WINDOW, BudgetGuard, GeminiUsage
from app.extraction.model_router import GuardedEmbedder, ModelRouter
from app.extraction.providers.base import EmbeddingFailed, ModelAuthRejected
from app.managers.extraction_manager import ExtractionOutcome
from app.models.incidents import Incident, IncidentReport
from app.models.reports import ReportExtraction
from app.repositories.extraction_pause_repository import ExtractionPauseRepository
from app.repositories.gemini_usage_repository import GeminiUsageRepository
from tests.extraction.fakes import FakeEmbedder, FakeVisionModel
from tests.extraction.harness import GEMINI, Harness, make_harness
from tests.factories import make_extraction, make_report

DAILY = 5
RPM = 100
REJECTED = "Gemini 403 PERMISSION_DENIED: Your API key was reported as leaked."


def _router_harness(
    session_factory: sessionmaker[Session],
    model: FakeVisionModel | None = None,
    embedder: FakeEmbedder | None = None,
    *,
    daily: int = DAILY,
) -> Harness:
    """The live wiring's guard in front of both fakes. Usage is what the database has
    committed plus the calls made so far in this run, which aren't committed yet."""
    model = model or FakeVisionModel(model_name=GEMINI)
    embedder = embedder or FakeEmbedder()

    def usage() -> GeminiUsage:
        with session_factory() as session:
            committed = GeminiUsageRepository(session).usage(RATE_WINDOW)
        in_flight = len(model.calls) + len(embedder.calls)
        return dataclasses.replace(committed, calls_today=committed.calls_today + in_flight)

    guard = BudgetGuard(daily_budget=daily, rpm=RPM)
    return make_harness(
        session_factory,
        model=model,
        embedder=embedder,
        caller=ModelRouter(gemini=model, guard=guard, usage=usage),
        embedding_caller=GuardedEmbedder(
            gemini=embedder,
            guard=guard,
            usage=usage,
            max_retry_delay=timedelta(seconds=Settings(_env_file=None).embedding_max_retry_delay_s),
        ),
    )


def _calls_today(session_factory: sessionmaker[Session]) -> int:
    with session_factory() as session:
        return GeminiUsageRepository(session).usage(RATE_WINDOW).calls_today


def _spend_the_daily_budget(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        report = make_report()
        session.add(report)
        session.flush()
        session.add(make_extraction(report.id, gemini_calls=DAILY))
        session.commit()


def _pause(session_factory: sessionmaker[Session]) -> ExtractionPause:
    with session_factory() as session:
        return ExtractionPauseRepository(session).current()


def _set_pause(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        now = session.execute(select(func.now())).scalar_one()
        ExtractionPauseRepository(session).set_paused(
            ExtractionPauseReason.RATE_LIMIT, now + timedelta(minutes=5)
        )
        session.commit()


def _placed_incident(session_factory: sessionmaker[Session], report_id: uuid.UUID) -> Incident:
    with session_factory() as session:
        link = session.scalars(
            select(IncidentReport).where(IncidentReport.report_id == report_id)
        ).one()
        incident = session.get_one(Incident, link.incident_id)
        session.expunge(incident)
        return incident


# 1.4: a rejected key


def test_rejected_key_ends_the_job_on_the_first_attempt_and_places_unclassified(
    session_factory: sessionmaker[Session],
) -> None:
    harness = make_harness(
        session_factory, model=FakeVisionModel([ModelAuthRejected(REJECTED, model=GEMINI)])
    )
    report_id = harness.add_report()

    result = harness.process(report_id, attempt=1, max_attempts=5)

    assert result.outcome is ExtractionOutcome.FAILED
    assert result.error_code is ExtractionErrorCode.MODEL_AUTH_REJECTED
    assert result.ends_job
    assert result.queue_error.startswith("MODEL_AUTH_REJECTED: Gemini 403")
    with session_factory() as session:
        row = session.scalars(select(ReportExtraction)).one()
    assert row.status == ExtractionStatus.FAILED
    assert row.gemini_calls == 1
    # The job won't run again, so the report must still reach the dispatcher.
    incident = _placed_incident(session_factory, report_id)
    assert result.incident_id == incident.id
    assert incident.damage_type is None


def test_embedder_rejecting_the_key_also_ends_the_job(
    session_factory: sessionmaker[Session],
) -> None:
    class RejectingEmbedder(FakeEmbedder):
        def embed(self, text: str) -> list[float]:
            self.calls.append(text)
            raise EmbeddingFailed(
                REJECTED, self.model_name, ExtractionErrorCode.MODEL_AUTH_REJECTED
            )

    harness = make_harness(session_factory, embedder=RejectingEmbedder())
    report_id = harness.add_report()

    result = harness.process(report_id, attempt=1, max_attempts=5)

    assert result.error_code is ExtractionErrorCode.MODEL_AUTH_REJECTED
    assert result.ends_job
    assert _placed_incident(session_factory, report_id).damage_type is None


def test_an_ordinary_failure_does_not_end_the_job(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory, model=FakeVisionModel(["{bad", "{bad"]))

    result = harness.process(harness.add_report(), attempt=1, max_attempts=5)

    assert result.error_code is ExtractionErrorCode.INVALID_OUTPUT
    assert not result.ends_job
    assert harness.count(Incident) == 0


# 1.7: the budget guard


def test_spent_budget_defers_to_midnight_and_pauses_without_a_failed_row(
    session_factory: sessionmaker[Session],
) -> None:
    _spend_the_daily_budget(session_factory)
    harness = _router_harness(session_factory)
    report_id = harness.add_report()

    result = harness.process(report_id, attempt=1, max_attempts=5)

    assert result.outcome is ExtractionOutcome.DEFERRED
    assert result.pause_reason is ExtractionPauseReason.DAILY_BUDGET
    assert result.deferred_until is not None
    midnight = result.deferred_until.astimezone(UTC)
    assert (midnight.hour, midnight.minute, midnight.second) == (0, 0, 0)
    assert midnight > datetime.now(UTC)
    assert harness.model.calls == []
    assert harness.embedder.calls == []
    assert harness.count(ReportExtraction, ReportExtraction.report_id == report_id) == 0
    assert harness.count(IncidentReport) == 0
    assert _pause(session_factory) == ExtractionPause(
        paused=True, reason=ExtractionPauseReason.DAILY_BUDGET, resumes_at=result.deferred_until
    )


def test_spent_budget_on_the_last_attempt_still_defers(
    session_factory: sessionmaker[Session],
) -> None:
    # A deferral isn't a failure, so the last-attempt placement doesn't apply.
    _spend_the_daily_budget(session_factory)
    harness = _router_harness(session_factory)

    result = harness.process(harness.add_report(), attempt=5, max_attempts=5)

    assert result.outcome is ExtractionOutcome.DEFERRED
    assert harness.count(IncidentReport) == 0


def test_a_successful_gemini_call_clears_the_pause(session_factory: sessionmaker[Session]) -> None:
    _set_pause(session_factory)
    harness = _router_harness(session_factory)

    result = harness.process(harness.add_report())

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    assert _pause(session_factory) == NOT_PAUSED


def test_a_cache_copy_leaves_the_pause_alone(session_factory: sessionmaker[Session]) -> None:
    harness = _router_harness(session_factory)
    content_hash = uuid.uuid4().hex
    harness.process(harness.add_report(content_hash=content_hash))
    _set_pause(session_factory)

    result = harness.process(harness.add_report(content_hash=content_hash))

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    assert len(harness.model.calls) == 1
    assert _pause(session_factory).paused


# Spent calls are counted even when the run is deferred.


def test_a_live_run_counts_the_generation_and_the_embedding(
    session_factory: sessionmaker[Session],
) -> None:
    harness = _router_harness(session_factory)

    result = harness.process(harness.add_report())

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    with session_factory() as session:
        row = session.scalars(select(ReportExtraction)).one()
    assert row.gemini_calls == 2
    assert _calls_today(session_factory) == 2


def test_a_repair_the_guard_blocks_still_records_the_first_call(
    session_factory: sessionmaker[Session],
) -> None:
    harness = _router_harness(
        session_factory, FakeVisionModel(["{bad"], model_name=GEMINI), daily=1
    )
    report_id = harness.add_report()

    result = harness.process(report_id, attempt=1, max_attempts=5)

    assert result.outcome is ExtractionOutcome.DEFERRED
    assert result.pause_reason is ExtractionPauseReason.DAILY_BUDGET
    assert len(harness.model.calls) == 1
    with session_factory() as session:
        row = session.scalars(select(ReportExtraction)).one()
    assert row.status == ExtractionStatus.FAILED
    assert row.gemini_calls == 1
    assert row.model == GEMINI
    assert row.error is not None
    assert row.error.startswith("DEFERRED: ")
    assert _calls_today(session_factory) == 1
    assert harness.count(IncidentReport) == 0
    assert _pause(session_factory).reason is ExtractionPauseReason.DAILY_BUDGET


def test_an_embedding_rate_limit_defers_and_records_both_calls(
    session_factory: sessionmaker[Session],
) -> None:
    limited = EmbeddingFailed(
        "Gemini 429 RESOURCE_EXHAUSTED", "gemini-embedding-001", rate_limited=True
    )
    harness = _router_harness(session_factory, embedder=FakeEmbedder(error=limited))
    report_id = harness.add_report()

    result = harness.process(report_id, attempt=5, max_attempts=5)

    # Even on the last attempt: a deferral isn't a failure, so nothing is placed.
    assert result.outcome is ExtractionOutcome.DEFERRED
    assert result.pause_reason is ExtractionPauseReason.RATE_LIMIT
    assert result.error_code is None
    with session_factory() as session:
        row = session.scalars(select(ReportExtraction)).one()
    assert row.status == ExtractionStatus.FAILED
    assert row.gemini_calls == 2
    assert row.model == GEMINI
    assert harness.count(IncidentReport) == 0
    assert _pause(session_factory).reason is ExtractionPauseReason.RATE_LIMIT


def test_an_embedding_the_guard_blocks_defers_after_the_generation(
    session_factory: sessionmaker[Session],
) -> None:
    harness = _router_harness(session_factory, daily=1)

    result = harness.process(harness.add_report())

    assert result.outcome is ExtractionOutcome.DEFERRED
    assert harness.embedder.calls == []
    assert _calls_today(session_factory) == 1
    with session_factory() as session:
        row = session.scalars(select(ReportExtraction)).one()
    assert row.status == ExtractionStatus.FAILED
    assert row.gemini_calls == 1
    assert row.error is not None
    assert row.error.startswith("DEFERRED: ")
