"""`ReportPhotoManager.photo`: bytes from the media store, or 404 `PHOTO_NOT_FOUND`."""

import uuid
from http import HTTPStatus
from pathlib import Path

import pytest
from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.domain import error_codes
from app.managers.report_photo_manager import ReportPhotoManager
from app.media.local import LocalMediaStore
from app.models.reports import Report
from tests.factories import make_report

KEY = "reports/abc/photo.jpg"


@pytest.fixture
def store(tmp_path: Path) -> LocalMediaStore:
    return LocalMediaStore(root=tmp_path, public_base_url="/media")


def _report(session: Session, photo_key: str | None) -> uuid.UUID:
    report = make_report(photo_key=photo_key)
    session.add(report)
    session.flush()
    return report.id


def _not_found(manager: ReportPhotoManager, report_id: uuid.UUID) -> None:
    with pytest.raises(ApiError) as raised:
        manager.photo(report_id)
    assert raised.value.code == error_codes.PHOTO_NOT_FOUND
    assert raised.value.status == HTTPStatus.NOT_FOUND


def test_found_returns_the_bytes(session: Session, store: LocalMediaStore) -> None:
    store.put(KEY, b"jpeg-bytes", "image/jpeg")
    report_id = _report(session, KEY)

    assert ReportPhotoManager(session=session, media=store).photo(report_id) == b"jpeg-bytes"


def test_no_report_is_404(session: Session, store: LocalMediaStore) -> None:
    _not_found(ReportPhotoManager(session=session, media=store), uuid.uuid4())


def test_deleted_report_is_404(session: Session, store: LocalMediaStore) -> None:
    store.put(KEY, b"jpeg-bytes", "image/jpeg")
    report_id = _report(session, KEY)
    session.execute(update(Report).where(Report.id == report_id).values(deleted_at=func.now()))

    _not_found(ReportPhotoManager(session=session, media=store), report_id)


def test_report_without_a_photo_is_404(session: Session, store: LocalMediaStore) -> None:
    _not_found(ReportPhotoManager(session=session, media=store), _report(session, None))


def test_missing_file_is_404(session: Session, store: LocalMediaStore) -> None:
    _not_found(ReportPhotoManager(session=session, media=store), _report(session, KEY))
