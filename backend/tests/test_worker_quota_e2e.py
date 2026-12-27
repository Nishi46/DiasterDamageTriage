"""Quota protection end to end: real queue and database, fake providers, the real wiring."""

from datetime import UTC, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.domain.enums import ExtractionPauseReason, JobStatus
from app.extraction.budget import RATE_WINDOW
from app.extraction.providers.base import EmbeddingFailed, ModelAuthRejected
from app.models.incidents import Incident, IncidentReport
from app.models.reports import ReportExtraction
from app.repositories.extraction_pause_repository import ExtractionPauseRepository
from tests.extraction.fakes import FakeEmbedder, FakeVisionModel
from tests.extraction.harness import GEMINI
from tests.factories import make_extraction, make_report
from tests.test_worker_e2e import Rig, _settings

# Above RATE_WINDOW, so it's honoured as Gemini sent it.
RETRY_DELAY_S = 90

DAILY = 3


@pytest.fixture
def rigs() -> Any:
    made: list[Rig] = []
    yield made
    for rig in made:
        rig.close()


def _spend_the_daily_budget(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        report = make_report()
        session.add(report)
        session.flush()
        session.add(make_extraction(report.id, gemini_calls=DAILY))
        session.commit()


def test_spent_budget_defers_the_job_to_midnight_and_refunds_the_attempt(
    session_factory: sessionmaker[Session], rigs: list[Rig]
) -> None:
    _spend_the_daily_budget(session_factory)
    rig = Rig(
        session_factory, _settings(gemini_daily_request_budget=DAILY, work_order_llm_reserve=0)
    )
    rigs.append(rig)
    report_id = rig.submit()

    rig.run_until_idle()

    job = rig.job(report_id)
    assert job.status == JobStatus.PENDING
    assert job.attempts == 0
    assert job.locked_by is None
    run_at = job.run_at.astimezone(UTC)
    assert (run_at.hour, run_at.minute, run_at.second, run_at.microsecond) == (0, 0, 0, 0)
    assert job.last_error is not None
    assert job.last_error.startswith("DEFERRED (daily_budget)")
    assert rig.model.calls == []
    assert rig.count(ReportExtraction, ReportExtraction.report_id == report_id) == 0
    with session_factory() as session:
        pause = ExtractionPauseRepository(session).current()
        assert run_at > session.execute(select(func.now())).scalar_one()
    assert pause.paused
    assert pause.reason is ExtractionPauseReason.DAILY_BUDGET
    assert pause.resumes_at == run_at
    # Nothing is runnable until midnight, so the next poll claims nothing.
    assert rig.worker.run_once() == 0


def test_rejected_key_fails_the_job_after_one_attempt_and_places_unclassified(
    session_factory: sessionmaker[Session], rigs: list[Rig]
) -> None:
    model = FakeVisionModel(
        [ModelAuthRejected("Gemini 403 PERMISSION_DENIED: leaked key", model=GEMINI)] * 5,
        model_name=GEMINI,
    )
    rig = Rig(session_factory, _settings(), model=model)
    rigs.append(rig)
    report_id = rig.submit()

    rig.run_until_idle()
    rig.make_due()
    rig.run_until_idle()

    job = rig.job(report_id)
    assert job.status == JobStatus.FAILED
    assert job.attempts == 1
    assert job.last_error is not None
    assert job.last_error.startswith("MODEL_AUTH_REJECTED: Gemini 403")
    assert len(model.calls) == 1
    assert rig.count(ReportExtraction, ReportExtraction.status == "failed") == 1
    with session_factory() as session:
        link = session.scalars(
            select(IncidentReport).where(IncidentReport.report_id == report_id)
        ).one()
        incident = session.get_one(Incident, link.incident_id)
        assert incident.damage_type is None


def test_an_embedding_rate_limit_defers_the_job_and_refunds_the_attempt(
    session_factory: sessionmaker[Session], rigs: list[Rig]
) -> None:
    limited = EmbeddingFailed(
        "Gemini 429 RESOURCE_EXHAUSTED", "gemini-embedding-001", rate_limited=True
    )
    rig = Rig(session_factory, _settings(), embedder=FakeEmbedder(error=limited))
    rigs.append(rig)
    report_id = rig.submit()

    rig.run_until_idle()

    job = rig.job(report_id)
    assert job.status == JobStatus.PENDING
    assert job.attempts == 0
    assert job.last_error is not None
    assert job.last_error.startswith("DEFERRED (rate_limit)")
    with session_factory() as session:
        row = session.scalars(select(ReportExtraction)).one()
    # The generation and the rate-limited embedding both count against the budget.
    assert row.gemini_calls == 2
    assert rig.count(IncidentReport) == 0


def test_an_embedding_quota_that_stays_exhausted_ends_the_job_unclassified(
    session_factory: sessionmaker[Session], rigs: list[Rig]
) -> None:
    max_attempts, max_deferrals = 2, 2
    limited = EmbeddingFailed(
        "Gemini 429 RESOURCE_EXHAUSTED",
        "gemini-embedding-001",
        rate_limited=True,
        retry_after_s=RETRY_DELAY_S,
    )
    rig = Rig(
        session_factory,
        _settings(queue_max_attempts=max_attempts, embedding_max_deferrals=max_deferrals),
        embedder=FakeEmbedder(error=limited),
    )
    rigs.append(rig)
    report_id = rig.submit()

    rig.run_until_idle()
    first = rig.job(report_id)
    with session_factory() as session:
        now = session.execute(select(func.now())).scalar_one()
    # Deferred by Gemini's retryDelay, not the fixed one-minute window (its floor).
    assert now + RATE_WINDOW < first.run_at <= now + timedelta(seconds=RETRY_DELAY_S)
    runs = 1
    while rig.job(report_id).status != JobStatus.FAILED:
        assert runs <= max_deferrals + max_attempts, "the job never ended"
        rig.make_due()
        rig.run_until_idle()
        runs += 1

    job = rig.job(report_id)
    assert runs == max_deferrals + max_attempts
    assert job.attempts == max_attempts
    assert job.last_error is not None
    assert job.last_error.startswith("EMBEDDING_FAILED: ")
    # One generation for the whole job; every embedding was a Gemini call too.
    assert len(rig.model.calls) == 1
    assert len(rig.embedder.calls) == runs
    deferred = ReportExtraction.error.startswith("DEFERRED: ")
    assert rig.count(ReportExtraction, deferred) == max_deferrals
    with session_factory() as session:
        link = session.scalars(
            select(IncidentReport).where(IncidentReport.report_id == report_id)
        ).one()
        assert session.get_one(Incident, link.incident_id).damage_type is None
