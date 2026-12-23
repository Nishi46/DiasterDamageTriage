from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.enums import JobStatus, LocationSource
from app.models.queue_jobs import QueueJob
from tests.factories import make_report


def _insert(session: Session, row: object) -> None:
    session.add(row)
    session.flush()


def _job(**overrides: Any) -> QueueJob:
    fields: dict[str, Any] = {
        "topic": "extract_report",
        "payload": {"report_id": "r1"},
        "dedupe_key": "r1",
        "status": JobStatus.PENDING,
        "max_attempts": 5,
    }
    fields.update(overrides)
    return QueueJob(**fields)


def test_job_gets_defaults(session: Session) -> None:
    job = _job()
    _insert(session, job)
    session.refresh(job)

    assert job.attempts == 0
    assert job.run_at is not None
    assert job.created_at is not None
    assert job.updated_at is not None
    assert job.locked_until is None
    assert job.locked_by is None


def test_duplicate_topic_and_dedupe_key_is_rejected(session: Session) -> None:
    _insert(session, _job())

    with pytest.raises(IntegrityError, match="idx_queue_jobs_topic_dedupe_key_unique"):
        _insert(session, _job())


def test_same_dedupe_key_on_another_topic_is_accepted(session: Session) -> None:
    _insert(session, _job())
    _insert(session, _job(topic="transcribe_report"))


def test_bad_job_status_is_rejected(session: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_queue_jobs_status"):
        _insert(session, _job(status="lost"))


@pytest.mark.parametrize("status", list(JobStatus))
def test_every_job_status_is_accepted(session: Session, status: JobStatus) -> None:
    _insert(session, _job(status=status, dedupe_key=str(status)))


def test_updated_at_trigger_fires_on_queue_jobs(session: Session) -> None:
    job = _job()
    _insert(session, job)
    session.commit()
    session.refresh(job)
    before = job.updated_at

    job.status = JobStatus.DONE
    session.commit()
    session.refresh(job)

    assert job.updated_at > before


def test_claimable_index_is_partial(session: Session) -> None:
    definition = session.execute(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'idx_queue_jobs_claimable'")
    ).scalar_one()
    assert "(topic, run_at)" in definition
    assert "pending" in definition
    assert "processing" in definition


def test_view_returns_location_accuracy_and_source_of_active_reports(session: Session) -> None:
    active = make_report(
        location="SRID=4326;POINT(-122.5 37.75)",
        location_accuracy_m=12.5,
        location_source=LocationSource.EXIF,
    )
    no_location = make_report(
        location=None, location_accuracy_m=None, location_source=LocationSource.NONE
    )
    deleted = make_report(deleted_at=datetime.now(UTC))
    for report in (active, no_location, deleted):
        _insert(session, report)

    rows = session.execute(
        text(
            "SELECT report_id, ST_X(location::geometry), ST_Y(location::geometry), "
            "accuracy_m, source FROM report_effective_locations"
        )
    ).all()
    by_id = {row[0]: tuple(row[1:]) for row in rows}

    assert by_id == {
        active.id: (-122.5, 37.75, 12.5, "exif"),
        no_location.id: (None, None, None, "none"),
    }


def test_view_location_is_geography(session: Session) -> None:
    column_type = session.execute(
        text(
            "SELECT udt_name FROM information_schema.columns "
            "WHERE table_name = 'report_effective_locations' AND column_name = 'location'"
        )
    ).scalar_one()
    assert column_type == "geography"
