import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.domain.enums import LocationSource, SourceType
from app.domain.geo import LonLat
from app.domain.intake import NewReport
from app.models.reports import Report
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.repositories.report_repository import ReportRepository


def new_report(**overrides: object) -> NewReport:
    fields: dict[str, object] = {
        "id": uuid.uuid4(),
        "client_submission_id": str(uuid.uuid4()),
        "source": SourceType.RESIDENT,
        "text": "Tree down on Main St",
        "photo_key": None,
        "point": LonLat(lon=-121.8747, lat=37.6624),
        "accuracy_m": 12.0,
        "location_source": LocationSource.GPS,
        "content_hash": "a" * 64,
        "photo_taken_at": None,
        "submitted_at": datetime(2026, 12, 22, 18, 0, tzinfo=UTC),
        "received_at": None,
    }
    fields.update(overrides)
    return NewReport(**fields)  # type: ignore[arg-type]


def test_topic_constant_matches_the_worker_default() -> None:
    assert EXTRACT_REPORT_TOPIC == "extract_report"


def test_insert_then_read_back_every_column(session: Session) -> None:
    taken = datetime(2026, 12, 22, 17, 0, tzinfo=UTC)
    report = new_report(
        photo_key="reports/x/photo.jpg", photo_taken_at=taken, content_hash="b" * 64
    )
    receipt = ReportRepository(session).insert(report)
    session.commit()

    row = session.scalars(select(Report).where(Report.id == report.id)).one()
    assert receipt.report_id == report.id
    assert receipt.created_at == row.created_at
    assert receipt.location_source is LocationSource.GPS
    assert row.client_submission_id == report.client_submission_id
    assert row.source == "resident"
    assert row.text == "Tree down on Main St"
    assert row.photo_key == "reports/x/photo.jpg"
    lon, lat = session.execute(
        select(
            func.ST_X(func.ST_GeomFromWKB(func.ST_AsBinary(Report.location))),
            func.ST_Y(func.ST_GeomFromWKB(func.ST_AsBinary(Report.location))),
        ).where(Report.id == report.id)
    ).one()
    assert (lon, lat) == (-121.8747, 37.6624)
    assert row.location_accuracy_m == 12.0
    assert row.location_source == "gps"
    assert row.content_hash == "b" * 64
    assert row.photo_taken_at == taken
    assert row.submitted_at == report.submitted_at
    assert row.received_at == row.created_at


def test_received_at_is_used_when_given(session: Session) -> None:
    simulated = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)
    report = new_report(received_at=simulated, source=SourceType.SIMULATOR)
    ReportRepository(session).insert(report)
    session.commit()
    row = session.scalars(select(Report).where(Report.id == report.id)).one()
    assert row.received_at == simulated
    assert row.created_at - simulated > timedelta(days=1)


def test_no_location_is_stored_as_null(session: Session) -> None:
    report = new_report(point=None, accuracy_m=None, location_source=LocationSource.NONE)
    ReportRepository(session).insert(report)
    session.commit()
    row = session.scalars(select(Report).where(Report.id == report.id)).one()
    assert row.location is None
    assert row.location_accuracy_m is None


def test_by_client_submission_id(session: Session) -> None:
    repo = ReportRepository(session)
    report = new_report()
    inserted = repo.insert(report)
    session.commit()

    assert repo.by_client_submission_id(report.client_submission_id) == inserted
    assert repo.by_client_submission_id("unknown") is None


def test_a_soft_deleted_row_is_not_found(session: Session) -> None:
    repo = ReportRepository(session)
    report = new_report()
    repo.insert(report)
    session.execute(update(Report).values(deleted_at=datetime.now(UTC)))
    session.commit()
    assert repo.by_client_submission_id(report.client_submission_id) is None


# photo_key (Feature 7's photo endpoint)


def test_photo_key_found(session: Session) -> None:
    repo = ReportRepository(session)
    receipt = repo.insert(new_report(photo_key="reports/x/photo.jpg"))

    assert repo.photo_key(receipt.report_id) == "reports/x/photo.jpg"


def test_photo_key_none_without_a_photo_a_report_or_when_deleted(session: Session) -> None:
    repo = ReportRepository(session)
    text_only = repo.insert(new_report())
    deleted = repo.insert(new_report(photo_key="reports/y/photo.jpg"))
    session.execute(
        update(Report).where(Report.id == deleted.report_id).values(deleted_at=func.now())
    )

    assert repo.photo_key(text_only.report_id) is None
    assert repo.photo_key(deleted.report_id) is None
    assert repo.photo_key(uuid.uuid4()) is None
