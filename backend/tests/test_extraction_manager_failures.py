import copy
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.domain.enums import ExtractionErrorCode, ExtractionMode, ExtractionStatus
from app.extraction.providers.base import ModelRateLimited, ModelRequestRejected
from app.managers.extraction_manager import ExtractionOutcome
from app.models.incidents import Incident, IncidentReport
from app.models.reports import ReportExtraction
from tests.extraction.fakes import VALID_OUTPUT, FakeEmbedder, FakeVisionModel
from tests.extraction.harness import GEMINI, make_harness

BAD_ENUM = {**copy.deepcopy(VALID_OUTPUT), "damage_type": "earthquake"}


def _rows(session_factory: sessionmaker[Session]) -> list[ReportExtraction]:
    with session_factory() as session:
        return list(session.scalars(select(ReportExtraction).order_by(ReportExtraction.created_at)))


def test_invalid_twice_writes_a_failed_row(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory, model=FakeVisionModel(["{bad", BAD_ENUM]))
    report_id = harness.add_report()

    result = harness.process(report_id, attempt=1, max_attempts=5)

    assert result.outcome is ExtractionOutcome.FAILED
    assert result.error_code is ExtractionErrorCode.INVALID_OUTPUT
    assert result.queue_error.startswith("INVALID_OUTPUT: ")
    [row] = _rows(session_factory)
    assert row.status == ExtractionStatus.FAILED
    assert row.error is not None
    assert row.error.startswith("INVALID_OUTPUT: ")
    assert row.gemini_calls == 2
    assert row.latency_ms is not None
    assert row.model == "fake-vision"
    assert row.raw_output is not None
    assert "earthquake" in row.raw_output["raw_text"]
    assert row.raw_output["validation_errors"]
    assert harness.count(Incident) == 0
    assert harness.embedder.calls == []


def test_last_attempt_places_unclassified(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory, model=FakeVisionModel(["{bad", BAD_ENUM]))
    report_id = harness.add_report()

    result = harness.process(report_id, attempt=5, max_attempts=5)

    assert result.outcome is ExtractionOutcome.FAILED
    assert harness.count(ReportExtraction, ReportExtraction.status == "failed") == 1
    with session_factory() as session:
        link = session.scalars(select(IncidentReport)).one()
        incident = session.get(Incident, link.incident_id)
    assert link.report_id == report_id
    assert result.incident_id == link.incident_id
    assert incident is not None
    assert incident.damage_type is None
    assert incident.priority is None


def test_request_rejected_is_a_failed_row(session_factory: sessionmaker[Session]) -> None:
    model = FakeVisionModel([ModelRequestRejected("Gemini 400 INVALID_ARGUMENT", model=GEMINI)])
    harness = make_harness(session_factory, model=model)

    result = harness.process(harness.add_report())

    assert result.error_code is ExtractionErrorCode.MODEL_REQUEST_REJECTED
    [row] = _rows(session_factory)
    assert row.error is not None
    assert row.error.startswith("MODEL_REQUEST_REJECTED: ")
    assert row.model == GEMINI
    assert row.gemini_calls == 1
    assert len(model.calls) == 1


def test_rate_limit_without_fallback_is_no_model_available(
    session_factory: sessionmaker[Session],
) -> None:
    model = FakeVisionModel([ModelRateLimited("Gemini 429", model=GEMINI, retry_after_s=30)])
    harness = make_harness(session_factory, model=model)

    result = harness.process(harness.add_report())

    assert result.outcome is ExtractionOutcome.FAILED
    assert result.error_code is ExtractionErrorCode.NO_MODEL_AVAILABLE


def test_embedding_failure(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory, embedder=FakeEmbedder(fail=True))

    result = harness.process(harness.add_report())

    assert result.error_code is ExtractionErrorCode.EMBEDDING_FAILED
    assert harness.count(ReportExtraction, ReportExtraction.status == "succeeded") == 0
    [row] = _rows(session_factory)
    assert row.gemini_calls == 2  # the generation, and the embedding that failed


def test_wrong_embedding_size_is_a_dimension_mismatch(
    session_factory: sessionmaker[Session],
) -> None:
    harness = make_harness(session_factory, embedder=FakeEmbedder(dimensions=767))

    result = harness.process(harness.add_report())

    assert result.error_code is ExtractionErrorCode.EMBEDDING_DIMENSION_MISMATCH
    assert harness.count(ReportExtraction, ReportExtraction.status == "succeeded") == 0


def test_photo_unreadable_fails_attempt(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory)
    report_id = harness.add_photo_report(photo=b"\xff\xd8 not really a jpeg")

    result = harness.process(report_id)

    assert result.error_code is ExtractionErrorCode.PHOTO_UNREADABLE
    assert harness.model.calls == []
    [row] = _rows(session_factory)
    assert row.model == "none"
    assert row.gemini_calls == 0


def test_missing_photo_fails_attempt(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory)
    report_id = harness.add_report(photo_key="reports/gone/photo.jpg")

    result = harness.process(report_id)

    assert result.error_code is ExtractionErrorCode.PHOTO_UNREADABLE


def test_missing_report_fails_without_a_row(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory)

    result = harness.process(uuid.uuid4())

    assert result.outcome is ExtractionOutcome.FAILED
    assert result.error_code is ExtractionErrorCode.REPORT_NOT_FOUND
    assert harness.count(ReportExtraction) == 0


def test_replay_with_a_database_hit_copies_with_zero_calls(
    session_factory: sessionmaker[Session],
) -> None:
    live = make_harness(session_factory)
    first = live.add_report(content_hash="storm-1")
    live.process(first)
    replay = make_harness(session_factory, mode=ExtractionMode.REPLAY)
    second = replay.add_report(content_hash="storm-1")

    result = replay.process(second)

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    assert replay.model.calls == []
    assert replay.embedder.calls == []
    assert _rows(session_factory)[-1].source_extraction_id is not None


def test_replay_miss_makes_zero_model_calls(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory, mode=ExtractionMode.REPLAY)
    report_id = harness.add_photo_report()

    result = harness.process(report_id)

    assert result.outcome is ExtractionOutcome.FAILED
    assert result.error_code is ExtractionErrorCode.REPLAY_CACHE_MISS
    assert harness.model.calls == []
    assert harness.embedder.calls == []
    [row] = _rows(session_factory)
    assert row.error is not None
    assert row.error.startswith("REPLAY_CACHE_MISS: ")
    assert row.model == "none"


def test_replay_miss_on_last_attempt_places_unclassified(
    session_factory: sessionmaker[Session],
) -> None:
    harness = make_harness(session_factory, mode=ExtractionMode.REPLAY)

    harness.process(harness.add_report(), attempt=5, max_attempts=5)

    assert harness.count(Incident, Incident.damage_type.is_(None)) == 1


def test_place_unclassified_places_once(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory)
    report_id = harness.add_report()

    first = harness.manager.place_unclassified(report_id)
    second = harness.manager.place_unclassified(report_id)

    assert first is not None
    assert second == first
    assert harness.count(Incident) == 1
    assert harness.count(IncidentReport, IncidentReport.deleted_at.is_(None)) == 1


def test_place_unclassified_keeps_an_existing_placement(
    session_factory: sessionmaker[Session],
) -> None:
    harness = make_harness(session_factory)
    report_id = harness.add_report()
    placed = harness.process(report_id)

    again = harness.manager.place_unclassified(report_id)

    assert again == placed.incident_id
    assert harness.count(Incident) == 1


def test_place_unclassified_skips_a_missing_or_deleted_report(
    session_factory: sessionmaker[Session],
) -> None:
    harness = make_harness(session_factory)
    deleted = harness.add_report(deleted_at=datetime.now(UTC))

    assert harness.manager.place_unclassified(uuid.uuid4()) is None
    assert harness.manager.place_unclassified(deleted) is None
    assert harness.count(Incident) == 0
