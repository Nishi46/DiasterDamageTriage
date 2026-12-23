import io
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import ApiError
from app.domain.content_hash import content_hash
from app.domain.enums import JobStatus, LocationSource, SourceType
from app.domain.location import ClientLocation
from app.media.local import LocalMediaStore
from app.models.queue_jobs import QueueJob
from app.models.reports import Report
from app.queue.topics import EXTRACT_REPORT_TOPIC
from tests import images
from tests.intake_helpers import ELSEWHERE, IN_TOWN, build_manager, command, local_media


@pytest.fixture
def media(tmp_path: Path) -> LocalMediaStore:
    return local_media(tmp_path)


def count(session: Session, model: type[Report] | type[QueueJob]) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_photo_text_and_good_gps(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    photo = images.jpeg(800, 600)
    cmd = command(photo=photo)

    result = build_manager(session, session_factory, media).submit(cmd)

    assert result.created is True
    receipt = result.receipt
    assert receipt.client_submission_id == cmd.client_submission_id
    assert receipt.location_source is LocationSource.GPS
    assert receipt.status == "received"

    report = session.scalars(select(Report)).one()
    assert report.id == receipt.report_id
    assert report.source == SourceType.RESIDENT
    assert report.location_source == LocationSource.GPS
    assert report.location_accuracy_m == 12.0
    assert report.photo_key == f"reports/{report.id}/photo.jpg"
    assert report.content_hash == content_hash(cmd.text, photo, None)
    assert report.received_at == report.created_at

    job = session.scalars(select(QueueJob)).one()
    assert job.topic == EXTRACT_REPORT_TOPIC
    assert job.payload == {"report_id": str(report.id)}
    assert job.dedupe_key == str(report.id)
    assert job.status == JobStatus.PENDING

    stored = Image.open(io.BytesIO(media.get(report.photo_key)))
    assert stored.format == "JPEG"
    assert len(stored.getexif()) == 0


def test_text_and_pin_is_manual_with_forced_accuracy(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    cmd = command(location=ClientLocation(LocationSource.MANUAL, IN_TOWN, 4.0))
    build_manager(session, session_factory, media).submit(cmd)
    report = session.scalars(select(Report)).one()
    assert report.location_source == LocationSource.MANUAL
    assert report.location_accuracy_m == 30
    assert report.photo_key is None


def test_fresh_in_town_exif_photo_with_no_location(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    taken = datetime.now(UTC) - timedelta(hours=1)
    exif = images.make_exif(
        lat=IN_TOWN.lat, lon=IN_TOWN.lon, taken_at=taken.replace(tzinfo=None), offset="+00:00"
    )
    cmd = command(
        text=None,
        photo=images.jpeg(exif=exif),
        location=ClientLocation(LocationSource.NONE),
    )

    result = build_manager(session, session_factory, media).submit(cmd)

    assert result.receipt.location_source is LocationSource.EXIF
    report = session.scalars(select(Report)).one()
    assert report.location_source == LocationSource.EXIF
    assert report.location_accuracy_m == 50
    assert report.photo_taken_at == taken.replace(microsecond=0)


def test_client_exif_fields_are_used_when_the_photo_has_none(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    # The phone read EXIF before shrinking, so the upload itself carries none.
    taken = datetime.now(UTC) - timedelta(hours=2)
    cmd = command(
        photo=images.jpeg(),
        location=ClientLocation(LocationSource.NONE),
        exif_point=IN_TOWN,
        exif_taken_at=taken,
    )
    result = build_manager(session, session_factory, media).submit(cmd)
    assert result.receipt.location_source is LocationSource.EXIF
    assert session.scalars(select(Report)).one().photo_taken_at == taken


def test_stale_exif_is_not_the_location_but_its_time_is_stored(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    # Edge case 4.
    taken = datetime.now(UTC) - timedelta(days=3)
    cmd = command(
        photo=images.jpeg(),
        location=ClientLocation(LocationSource.NONE),
        exif_point=IN_TOWN,
        exif_taken_at=taken,
    )
    result = build_manager(session, session_factory, media).submit(cmd)
    assert result.receipt.location_source is LocationSource.NONE
    report = session.scalars(select(Report)).one()
    assert report.location is None
    assert report.photo_taken_at == taken


def test_text_only_without_location(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    # Edge case 12.
    cmd = command(location=ClientLocation(LocationSource.NONE))
    result = build_manager(session, session_factory, media).submit(cmd)
    assert result.receipt.location_source is LocationSource.NONE
    assert count(session, QueueJob) == 1


def test_simulator_access_sets_source_and_received_at(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    simulated = datetime(2026, 11, 3, 4, 5, 6, tzinfo=UTC)
    cmd = command(
        client_submission_id="sim:run-1:7",
        simulator=True,
        source=SourceType.SIMULATOR,
        simulated_received_at=simulated,
    )
    build_manager(session, session_factory, media).submit(cmd)
    report = session.scalars(select(Report)).one()
    assert report.source == SourceType.SIMULATOR
    assert report.received_at == simulated


def test_source_is_resident_without_simulator_access(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    cmd = command(source=SourceType.EVAL, simulated_received_at=datetime(2026, 1, 1, tzinfo=UTC))
    build_manager(session, session_factory, media).submit(cmd)
    report = session.scalars(select(Report)).one()
    assert report.source == SourceType.RESIDENT
    assert report.received_at == report.created_at


def test_gps_outside_town_is_rejected(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    cmd = command(location=ClientLocation(LocationSource.GPS, ELSEWHERE, 10.0))
    with pytest.raises(ApiError) as err:
        build_manager(session, session_factory, media).submit(cmd)
    assert err.value.status == 422
    assert err.value.code == "OUTSIDE_SERVICE_AREA"
    assert "Pleasanton" in err.value.message


def test_exif_outside_town_is_accepted(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    # Edge case 5.
    cmd = command(
        location=ClientLocation(LocationSource.NONE),
        exif_point=ELSEWHERE,
        exif_taken_at=datetime.now(UTC),
    )
    result = build_manager(session, session_factory, media).submit(cmd)
    assert result.created is True
    assert result.receipt.location_source is LocationSource.NONE


def test_each_report_gets_its_own_id(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    manager = build_manager(session, session_factory, media)
    first = manager.submit(command()).receipt.report_id
    second = manager.submit(command()).receipt.report_id
    assert first != second
    assert isinstance(first, uuid.UUID)
    assert count(session, Report) == 2
    assert count(session, QueueJob) == 2
