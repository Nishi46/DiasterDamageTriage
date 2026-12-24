import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import ApiError
from app.domain.enums import LocationSource
from app.domain.location import ClientLocation
from app.media.local import LocalMediaStore
from app.models.queue_jobs import QueueJob
from app.models.reports import Report
from tests import images
from tests.intake_helpers import ELSEWHERE, build_manager, command, local_media


class ExplodingQueue:
    """Raises inside the transaction, after the report insert."""

    def enqueue(
        self, session: Session, topic: str, payload: dict[str, Any], dedupe_key: str
    ) -> uuid.UUID:
        raise RuntimeError("queue is down")

    def claim(self, topic: str, worker_id: str, limit: int) -> list[Any]:
        raise NotImplementedError

    def complete(self, job_id: uuid.UUID, worker_id: str) -> None:
        raise NotImplementedError

    def fail(self, job_id: uuid.UUID, worker_id: str, error: str, *, final: bool = False) -> None:
        raise NotImplementedError

    def defer(self, job_id: uuid.UUID, worker_id: str, run_at: datetime, reason: str) -> None:
        raise NotImplementedError

    def heartbeat(self, job_id: uuid.UUID, worker_id: str) -> bool:
        raise NotImplementedError

    def stats(self) -> dict[str, int]:
        raise NotImplementedError


class UndeletableMediaStore(LocalMediaStore):
    def delete(self, key: str) -> None:
        raise OSError("disk says no")


def count(session: Session, model: type[Report] | type[QueueJob]) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def stored_files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()]


def test_a_failing_transaction_stores_nothing_and_deletes_the_photo(
    session: Session, session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    # Edge case 10.
    media = local_media(tmp_path)
    manager = build_manager(session, session_factory, media, queue=ExplodingQueue())

    with pytest.raises(RuntimeError, match="queue is down"):
        manager.submit(command(photo=images.jpeg()))

    assert count(session, Report) == 0
    assert count(session, QueueJob) == 0
    assert stored_files(tmp_path) == []


def test_a_failed_photo_delete_is_logged_with_the_key(
    session: Session,
    session_factory: sessionmaker[Session],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    media = UndeletableMediaStore(root=tmp_path, public_base_url="/media")
    manager = build_manager(session, session_factory, media, queue=ExplodingQueue())

    with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError, match="queue is down"):
        manager.submit(command(photo=images.jpeg()))

    (orphan,) = stored_files(tmp_path)
    key = str(orphan.relative_to(tmp_path))
    assert any(key in record.getMessage() for record in caplog.records)
    assert count(session, Report) == 0


def test_an_unsupported_photo_stores_nothing(
    session: Session, session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    manager = build_manager(session, session_factory, local_media(tmp_path))
    with pytest.raises(ApiError) as err:
        manager.submit(command(photo=b"not an image at all" * 10))
    assert err.value.status == 415
    assert err.value.code == "UNSUPPORTED_MEDIA_TYPE"
    assert stored_files(tmp_path) == []
    assert count(session, Report) == 0


def test_a_too_large_photo_is_413(
    session: Session, session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    manager = build_manager(session, session_factory, local_media(tmp_path))
    with pytest.raises(ApiError) as err:
        manager.submit(command(photo=b"\0" * (10 * 1024 * 1024 + 1)))
    assert err.value.status == 413
    assert err.value.code == "PAYLOAD_TOO_LARGE"


def test_outside_service_area_stores_nothing(
    session: Session, session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    manager = build_manager(session, session_factory, local_media(tmp_path))
    cmd = command(photo=images.jpeg(), location=ClientLocation(LocationSource.GPS, ELSEWHERE, 5.0))
    with pytest.raises(ApiError) as err:
        manager.submit(cmd)
    assert err.value.code == "OUTSIDE_SERVICE_AREA"
    assert stored_files(tmp_path) == []
    assert count(session, Report) == 0
