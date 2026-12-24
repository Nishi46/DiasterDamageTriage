"""An embedding quota that stays exhausted (week-2 review, week-3 task 1.6).

Each run here builds a fresh harness, so a new manager with no memory of earlier runs:
what carries over (the deferral count, the saved generation) comes from the database,
as it would after a worker restart.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import ExtractionErrorCode, ExtractionPauseReason, ExtractionStatus
from app.extraction.providers.base import EmbeddingFailed
from app.managers.extraction_manager import ExtractionOutcome, ExtractionResult
from app.models.incidents import Incident, IncidentReport
from app.models.reports import ReportExtraction
from tests.extraction.fakes import FakeEmbedder, FakeVisionModel
from tests.extraction.harness import GEMINI, Harness
from tests.test_extraction_quota import _router_harness

MAX_DEFERRALS = Settings(_env_file=None).embedding_max_deferrals
MAX_ATTEMPTS = 5
# High enough that the budget guard never blocks: these tests are about Gemini's own 429s.
NO_BUDGET_LIMIT = 10_000


def _limited() -> EmbeddingFailed:
    return EmbeddingFailed(
        "Gemini 429 RESOURCE_EXHAUSTED", "gemini-embedding-001", rate_limited=True
    )


def _harness(
    session_factory: sessionmaker[Session], *, embedding_works: bool, daily: int = NO_BUDGET_LIMIT
) -> Harness:
    embedder = FakeEmbedder() if embedding_works else FakeEmbedder(error=_limited())
    return _router_harness(
        session_factory, FakeVisionModel(model_name=GEMINI), embedder, daily=daily
    )


def _run(
    session_factory: sessionmaker[Session],
    report_id: uuid.UUID,
    *,
    embedding_works: bool,
    attempt: int = 1,
) -> tuple[ExtractionResult, Harness]:
    harness = _harness(session_factory, embedding_works=embedding_works)
    result = harness.process(report_id, attempt=attempt, max_attempts=MAX_ATTEMPTS)
    return result, harness


def _rows(session_factory: sessionmaker[Session]) -> list[ReportExtraction]:
    with session_factory() as session:
        return list(
            session.scalars(select(ReportExtraction).order_by(ReportExtraction.created_at)).all()
        )


def test_the_default_limit_is_three() -> None:
    assert MAX_DEFERRALS == 3


def test_the_next_run_reuses_the_generation_a_rate_limited_embedding_stopped(
    session_factory: sessionmaker[Session],
) -> None:
    first = _harness(session_factory, embedding_works=False)
    report_id = first.add_report()
    assert first.process(report_id).outcome is ExtractionOutcome.DEFERRED
    assert len(first.model.calls) == 1

    result, second = _run(session_factory, report_id, embedding_works=True)

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    assert second.model.calls == []
    assert len(second.embedder.calls) == 1
    succeeded = [r for r in _rows(session_factory) if r.status == ExtractionStatus.SUCCEEDED]
    [row] = succeeded
    assert row.model == GEMINI
    # Only the embedding is new; the generation was counted on the deferred row.
    assert row.gemini_calls == 1
    assert row.embedding is not None
    assert second.count(IncidentReport) == 1


def test_deferrals_up_to_the_limit_refund_the_attempt_then_it_is_spent(
    session_factory: sessionmaker[Session],
) -> None:
    report_id = _harness(session_factory, embedding_works=False).add_report()
    generations = 0
    for _ in range(MAX_DEFERRALS):
        result, harness = _run(session_factory, report_id, embedding_works=False)
        generations += len(harness.model.calls)
        assert result.outcome is ExtractionOutcome.DEFERRED
        assert result.pause_reason is ExtractionPauseReason.RATE_LIMIT

    result, harness = _run(session_factory, report_id, embedding_works=False)
    generations += len(harness.model.calls)

    assert result.outcome is ExtractionOutcome.FAILED
    assert result.error_code is ExtractionErrorCode.EMBEDDING_FAILED
    assert result.incident_id is None  # not the last attempt, so not placed yet
    assert harness.count(IncidentReport) == 0
    # One generation for the whole job: every later run reused it.
    assert generations == 1
    last = _rows(session_factory)[-1]
    assert last.status == ExtractionStatus.FAILED
    assert last.error is not None
    assert last.error.startswith(f"{ExtractionErrorCode.EMBEDDING_FAILED}: ")
    assert last.gemini_calls == 1


def test_the_final_attempt_after_the_limit_places_the_report_unclassified(
    session_factory: sessionmaker[Session],
) -> None:
    report_id = _harness(session_factory, embedding_works=False).add_report()
    for _ in range(MAX_DEFERRALS):
        _run(session_factory, report_id, embedding_works=False)

    result, harness = _run(session_factory, report_id, embedding_works=False, attempt=MAX_ATTEMPTS)

    assert result.outcome is ExtractionOutcome.FAILED
    assert result.incident_id is not None
    with session_factory() as session:
        incident = session.get_one(Incident, result.incident_id)
        assert incident.damage_type is None
    assert harness.count(IncidentReport) == 1


def test_budget_guard_deferrals_never_count_toward_the_limit(
    session_factory: sessionmaker[Session],
) -> None:
    # A daily budget of 1: the generation passes, then the guard blocks every embedding.
    report_id = _harness(session_factory, embedding_works=True).add_report()
    for _ in range(MAX_DEFERRALS + 2):
        harness = _harness(session_factory, embedding_works=True, daily=1)
        result = harness.process(report_id, attempt=1, max_attempts=MAX_ATTEMPTS)
        assert result.outcome is ExtractionOutcome.DEFERRED
        assert result.pause_reason is ExtractionPauseReason.DAILY_BUDGET
        assert harness.embedder.calls == []
    assert sum(r.gemini_calls for r in _rows(session_factory)) == 1


def test_a_saved_generation_for_another_report_is_not_reused(
    session_factory: sessionmaker[Session],
) -> None:
    first = _harness(session_factory, embedding_works=False)
    first.process(first.add_report())
    second = _harness(session_factory, embedding_works=True)

    result = second.process(second.add_report(text="Flooded underpass on Main"))

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    assert len(second.model.calls) == 1
