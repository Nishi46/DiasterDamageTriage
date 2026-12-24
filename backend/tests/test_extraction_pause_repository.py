from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.enums import ExtractionPauseReason
from app.domain.extraction_pause import NOT_PAUSED, ExtractionPause
from app.models.system_flags import SystemFlag
from app.repositories.extraction_pause_repository import (
    EXTRACTION_PAUSE_KEY,
    ExtractionPauseRepository,
)


def _db_now(session: Session) -> datetime:
    return session.execute(select(func.now())).scalar_one()


def test_no_row_reads_as_not_paused(session: Session) -> None:
    assert ExtractionPauseRepository(session).current() == NOT_PAUSED


def test_set_reads_back_with_reason_and_resumes_at(session: Session) -> None:
    resumes_at = _db_now(session) + timedelta(hours=3)
    repo = ExtractionPauseRepository(session)

    repo.set_paused(ExtractionPauseReason.DAILY_BUDGET, resumes_at)
    session.commit()

    assert repo.current() == ExtractionPause(
        paused=True, reason=ExtractionPauseReason.DAILY_BUDGET, resumes_at=resumes_at
    )


def test_expired_pause_reads_as_not_paused(session: Session) -> None:
    repo = ExtractionPauseRepository(session)
    repo.set_paused(ExtractionPauseReason.RATE_LIMIT, _db_now(session) - timedelta(seconds=1))
    session.commit()

    assert repo.current() == NOT_PAUSED


def test_clear_reads_as_not_paused(session: Session) -> None:
    repo = ExtractionPauseRepository(session)
    repo.set_paused(ExtractionPauseReason.DAILY_BUDGET, _db_now(session) + timedelta(hours=1))
    session.commit()

    repo.clear()
    session.commit()

    assert repo.current() == NOT_PAUSED


def test_clear_without_a_row_is_harmless(session: Session) -> None:
    ExtractionPauseRepository(session).clear()
    session.commit()

    assert ExtractionPauseRepository(session).current() == NOT_PAUSED


def test_two_sets_leave_one_row_with_the_latest_values(session: Session) -> None:
    now = _db_now(session)
    repo = ExtractionPauseRepository(session)
    repo.set_paused(ExtractionPauseReason.RATE_LIMIT, now + timedelta(seconds=30))
    repo.set_paused(ExtractionPauseReason.DAILY_BUDGET, now + timedelta(hours=2))
    session.commit()

    rows = session.scalars(select(SystemFlag).where(SystemFlag.key == EXTRACTION_PAUSE_KEY)).all()
    assert len(rows) == 1
    assert repo.current().reason is ExtractionPauseReason.DAILY_BUDGET
    assert repo.current().resumes_at == now + timedelta(hours=2)


def test_resumes_at_is_utc(session: Session) -> None:
    repo = ExtractionPauseRepository(session)
    repo.set_paused(ExtractionPauseReason.DAILY_BUDGET, _db_now(session) + timedelta(hours=1))
    session.commit()

    resumes_at = repo.current().resumes_at
    assert resumes_at is not None
    assert resumes_at.utcoffset() == timedelta(0)
