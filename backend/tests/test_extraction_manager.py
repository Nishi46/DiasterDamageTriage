import math
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.domain.enums import ExtractionStatus
from app.managers.extraction_manager import ExtractionOutcome
from app.models.incidents import Incident, IncidentEvent, IncidentReport
from app.models.reports import ReportExtraction
from tests.extraction.fakes import VALID_OUTPUT
from tests.extraction.harness import GEMINI, make_harness


def _extractions(session_factory: sessionmaker[Session]) -> list[ReportExtraction]:
    with session_factory() as session:
        return list(session.scalars(select(ReportExtraction).order_by(ReportExtraction.created_at)))


def test_happy_path_row_fields(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory)
    report_id = harness.add_photo_report(text="Oak down on Maple")

    result = harness.process(report_id)

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    [row] = _extractions(session_factory)
    assert result.extraction_id == row.id
    assert row.status == ExtractionStatus.SUCCEEDED
    assert row.report_id == report_id
    assert row.prompt_version == "v1"
    assert row.model == GEMINI
    assert row.embedding_model == "gemini-embedding-001"
    assert row.latency_ms is not None
    assert row.latency_ms >= 0
    assert row.gemini_calls == 2  # the generation and the embedding
    assert row.embedding is not None
    assert len(row.embedding) == 768
    assert row.raw_output == VALID_OUTPUT
    assert row.source_extraction_id is None


def test_happy_path_places_one_incident(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory)
    report_id = harness.add_photo_report()

    result = harness.process(report_id)

    assert harness.count(Incident) == 1
    assert harness.count(IncidentEvent, IncidentEvent.kind == "create") == 1
    with session_factory() as session:
        link = session.scalars(select(IncidentReport)).one()
        incident = session.get(Incident, link.incident_id)
    assert link.report_id == report_id
    assert result.incident_id == link.incident_id
    assert incident is not None
    assert incident.damage_type == "fallen_tree"
    assert incident.priority is None


def test_model_receives_the_photo_and_the_text(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory)
    report_id = harness.add_photo_report(text="Oak down on Maple")

    harness.process(report_id)

    [request] = harness.model.calls
    assert request.photo is not None
    assert request.photo_mime_type == "image/jpeg"
    assert "Oak down on Maple" in request.user


def test_embedding_text_is_summary_text_and_transcript(
    session_factory: sessionmaker[Session],
) -> None:
    harness = make_harness(session_factory)
    report_id = harness.add_report(text="Oak down on Maple")

    harness.process(report_id)

    assert harness.embedder.calls == [f"{VALID_OUTPUT['summary']}\nOak down on Maple"]


def test_same_report_again_is_already_done_with_zero_calls(
    session_factory: sessionmaker[Session],
) -> None:
    harness = make_harness(session_factory)
    report_id = harness.add_report()
    harness.process(report_id)

    result = harness.process(report_id)

    assert result.outcome is ExtractionOutcome.ALREADY_DONE
    assert len(harness.model.calls) == 1
    assert len(harness.embedder.calls) == 1
    assert harness.count(ReportExtraction) == 1
    assert harness.count(IncidentReport) == 1


def test_same_content_copies_with_zero_calls(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory)
    first = harness.add_report(content_hash="same-bytes")
    second = harness.add_report(content_hash="same-bytes")
    harness.process(first)

    result = harness.process(second)

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    assert len(harness.model.calls) == 1
    assert len(harness.embedder.calls) == 1
    original, copy = _extractions(session_factory)
    assert copy.report_id == second
    assert copy.source_extraction_id == original.id
    assert copy.model == original.model
    assert copy.gemini_calls == 0
    assert copy.latency_ms == original.latency_ms
    assert copy.raw_output == original.raw_output
    assert copy.embedding is not None
    assert original.embedding is not None
    assert all(math.isclose(a, b) for a, b in zip(copy.embedding, original.embedding, strict=True))
    assert harness.count(Incident) == 2


def test_extraction_without_placement_is_placed_without_a_new_row(
    session_factory: sessionmaker[Session],
) -> None:
    # The crash window: the extraction committed but the placement didn't (impossible in one
    # transaction today, but Feature 5 may re-place). The existing row is reused.
    harness = make_harness(session_factory)
    report_id = harness.add_report()
    harness.process(report_id)
    with session_factory() as session:
        link = session.scalars(select(IncidentReport)).one()
        link.removed_by_event_id = link.added_by_event_id
        link.deleted_at = datetime.now(UTC)
        session.commit()

    result = harness.process(report_id)

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    assert harness.count(ReportExtraction) == 1
    assert harness.count(IncidentReport, IncidentReport.deleted_at.is_(None)) == 1
    assert len(harness.model.calls) == 1


def test_soft_deleted_report_is_skipped(session_factory: sessionmaker[Session]) -> None:
    harness = make_harness(session_factory)
    report_id = harness.add_report(deleted_at=datetime.now(UTC))

    result = harness.process(report_id)

    assert result.outcome is ExtractionOutcome.SKIPPED_DELETED
    assert harness.model.calls == []
    assert harness.count(ReportExtraction) == 0
    assert harness.count(Incident) == 0
