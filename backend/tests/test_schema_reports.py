from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.domain.enums import ExtractionStatus, LocationSource
from app.models.reports import Report, ReportExtraction
from tests.factories import make_extraction, make_report


def _insert(session: Session, row: object) -> None:
    session.add(row)
    session.flush()


def test_valid_report_gets_server_defaults(session: Session) -> None:
    report = make_report()
    _insert(session, report)
    session.commit()

    stored = session.get(Report, report.id)
    assert stored is not None
    assert stored.id is not None
    assert stored.created_at is not None
    assert stored.deleted_at is None


@pytest.mark.parametrize(
    "content",
    [
        {"text": "only text", "photo_key": None, "audio_key": None},
        {"text": None, "photo_key": "photos/a.jpg", "audio_key": None},
        {"text": None, "photo_key": None, "audio_key": "audio/a.webm"},
    ],
)
def test_report_with_one_kind_of_content_is_accepted(
    session: Session, content: dict[str, str | None]
) -> None:
    _insert(session, make_report(**content))


@pytest.mark.parametrize("empty_text", [None, "", "   "])
def test_report_without_any_content_is_rejected(session: Session, empty_text: str | None) -> None:
    with pytest.raises(IntegrityError, match="ck_reports_has_content"):
        _insert(session, make_report(text=empty_text, photo_key=None, audio_key=None))


def test_duplicate_active_client_submission_id_is_rejected(session: Session) -> None:
    _insert(session, make_report(client_submission_id="phone-1"))

    with pytest.raises(IntegrityError, match="idx_reports_client_submission_id_unique"):
        _insert(session, make_report(client_submission_id="phone-1"))


def test_client_submission_id_is_reusable_after_soft_delete(session: Session) -> None:
    first = make_report(client_submission_id="phone-1")
    _insert(session, first)
    first.deleted_at = datetime.now(UTC)
    session.flush()

    _insert(session, make_report(client_submission_id="phone-1"))


def test_bad_location_source_is_rejected(session: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_reports_location_source"):
        _insert(session, make_report(location_source="satellite"))


def test_bad_source_is_rejected(session: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_reports_source"):
        _insert(session, make_report(source="twitter"))


@pytest.mark.parametrize("location_source", list(LocationSource))
def test_every_location_source_value_is_accepted(
    session: Session, location_source: LocationSource
) -> None:
    _insert(session, make_report(location_source=location_source))


def test_report_without_location_is_accepted(session: Session) -> None:
    _insert(
        session,
        make_report(location=None, location_accuracy_m=None, location_source=LocationSource.NONE),
    )


def test_location_round_trips_as_wgs84_point(session: Session) -> None:
    report = make_report(location="SRID=4326;POINT(-122.5 37.75)")
    _insert(session, report)

    row = session.execute(
        text("SELECT ST_X(location::geometry), ST_Y(location::geometry) FROM reports")
    ).one()
    assert tuple(row) == (-122.5, 37.75)


@pytest.mark.parametrize("missing", ["client_submission_id", "content_hash", "submitted_at"])
def test_required_report_columns_are_not_null(session: Session, missing: str) -> None:
    with pytest.raises(IntegrityError, match="not-null"):
        _insert(session, make_report(**{missing: None}))


def test_received_at_defaults_to_created_at(session: Session) -> None:
    report = make_report()
    del report.received_at
    _insert(session, report)
    session.refresh(report)

    assert report.received_at == report.created_at


def test_explicit_null_received_at_is_rejected(session: Session) -> None:
    with pytest.raises(IntegrityError, match="received_at"):
        session.execute(
            text(
                "INSERT INTO reports (client_submission_id, source, text, location_source, "
                "content_hash, submitted_at, received_at) "
                "VALUES ('c', 'resident', 'x', 'none', 'h', now(), NULL)"
            )
        )


def test_valid_extraction_is_stored(session: Session) -> None:
    report = make_report()
    _insert(session, report)
    extraction = make_extraction(report.id)
    _insert(session, extraction)
    session.commit()

    stored = session.scalars(select(ReportExtraction)).one()
    assert stored.report_id == report.id
    assert stored.embedding is not None
    assert len(stored.embedding) == 768
    assert stored.source_extraction_id is None


def test_failed_extraction_without_output_is_accepted(session: Session) -> None:
    report = make_report()
    _insert(session, report)
    _insert(
        session,
        make_extraction(
            report.id,
            status=ExtractionStatus.FAILED,
            damage_type=None,
            severity=None,
            embedding=None,
            embedding_model=None,
            error="timeout",
        ),
    )


def test_hazards_default_to_empty_object(session: Session) -> None:
    report = make_report()
    _insert(session, report)
    _insert(
        session,
        ReportExtraction(
            report_id=report.id,
            status=ExtractionStatus.FAILED,
            model="gemini-2.5-flash",
            prompt_version="v1",
        ),
    )
    session.expire_all()

    assert session.scalars(select(ReportExtraction.hazards)).one() == {}


def test_embedding_of_wrong_size_is_rejected(session: Session) -> None:
    report = make_report()
    _insert(session, report)

    with pytest.raises(DataError, match="768"):
        _insert(session, make_extraction(report.id, embedding=[0.1, 0.2, 0.3]))


def test_embedding_without_embedding_model_is_rejected(session: Session) -> None:
    report = make_report()
    _insert(session, report)

    with pytest.raises(IntegrityError, match="ck_report_extractions_embedding_model"):
        _insert(session, make_extraction(report.id, embedding_model=None))


@pytest.mark.parametrize(
    ("column", "value", "constraint"),
    [
        ("status", "maybe", "ck_report_extractions_status"),
        ("damage_type", "earthquake", "ck_report_extractions_damage_type"),
        ("severity", "extreme", "ck_report_extractions_severity"),
    ],
)
def test_bad_extraction_enum_values_are_rejected(
    session: Session, column: str, value: str, constraint: str
) -> None:
    report = make_report()
    _insert(session, report)

    with pytest.raises(IntegrityError, match=constraint):
        _insert(session, make_extraction(report.id, **{column: value}))


def test_embedding_index_uses_hnsw_cosine(session: Session) -> None:
    definition = session.execute(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'idx_report_extractions_embedding'")
    ).scalar_one()
    assert "hnsw" in definition
    assert "vector_cosine_ops" in definition
