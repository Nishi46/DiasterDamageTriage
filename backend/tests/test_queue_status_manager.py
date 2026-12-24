"""Queue counts plus the extraction pause, as the stream's `queue.stats` carries them."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.domain.enums import ExtractionPauseReason
from app.domain.extraction_pause import NOT_PAUSED, ExtractionPause
from app.domain.queue_status import QueueStatus
from app.managers.queue_status_manager import (
    NeverPausedReader,
    QueueStatusManager,
    RepositoryPauseReader,
)
from app.repositories.extraction_pause_repository import ExtractionPauseRepository

RESUMES = datetime(2026, 12, 25, 0, 0, tzinfo=UTC)
COUNTS = {"pending": 3, "processing": 1, "done": 120, "failed": 2}


class FixedReader:
    def __init__(self, pause: ExtractionPause) -> None:
        self.pause = pause

    def current(self) -> ExtractionPause:
        return self.pause


def test_status_has_all_four_counts_and_null_pause_fields_when_running() -> None:
    manager = QueueStatusManager(queue_stats=lambda: dict(COUNTS), pause_reader=NeverPausedReader())

    assert manager.status() == QueueStatus(
        pending=3,
        processing=1,
        done=120,
        failed=2,
        extraction_paused=False,
        reason=None,
        resumes_at=None,
    )


def test_missing_counts_read_as_zero() -> None:
    manager = QueueStatusManager(queue_stats=lambda: {"done": 4}, pause_reader=NeverPausedReader())

    status = manager.status()

    assert (status.pending, status.processing, status.done, status.failed) == (0, 0, 4, 0)


@pytest.mark.parametrize("reason", list(ExtractionPauseReason))
def test_a_paused_reader_surfaces_the_reason_code_and_resumes_at(
    reason: ExtractionPauseReason,
) -> None:
    pause = ExtractionPause(paused=True, reason=reason, resumes_at=RESUMES)
    manager = QueueStatusManager(queue_stats=lambda: dict(COUNTS), pause_reader=FixedReader(pause))

    status = manager.status()

    assert (status.extraction_paused, status.reason, status.resumes_at) == (True, reason, RESUMES)


def test_never_paused_reader() -> None:
    assert NeverPausedReader().current() == NOT_PAUSED


# --- 18b: the real pause, end to end through Postgres ---


def _db_now(session: Session) -> datetime:
    return session.execute(select(func.now())).scalar_one()


def test_repository_reader_with_no_row_is_not_paused(
    session_factory: sessionmaker[Session],
) -> None:
    assert RepositoryPauseReader(session_factory).current() == NOT_PAUSED


def test_repository_reader_sees_a_daily_budget_pause(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        resumes_at = _db_now(session) + timedelta(hours=5)
        ExtractionPauseRepository(session).set_paused(
            ExtractionPauseReason.DAILY_BUDGET, resumes_at
        )
        session.commit()

    pause = RepositoryPauseReader(session_factory).current()

    assert pause == ExtractionPause(
        paused=True, reason=ExtractionPauseReason.DAILY_BUDGET, resumes_at=resumes_at
    )


def test_repository_reader_ignores_an_expired_pause(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        ExtractionPauseRepository(session).set_paused(
            ExtractionPauseReason.DAILY_BUDGET, _db_now(session) - timedelta(seconds=1)
        )
        session.commit()

    assert RepositoryPauseReader(session_factory).current() == NOT_PAUSED
