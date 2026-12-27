from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.extraction.budget import RATE_WINDOW
from app.repositories.gemini_usage_repository import GeminiUsageRepository
from tests.factories import make_extraction, make_report, make_work_order_llm_call


def _db_now(session: Session) -> datetime:
    return session.execute(select(func.now())).scalar_one()


def _add(session: Session, *, calls: int, at: datetime) -> None:
    report = make_report()
    session.add(report)
    session.flush()
    session.add(make_extraction(report.id, gemini_calls=calls, created_at=at))
    session.flush()


def _midnight_before(moment: datetime) -> datetime:
    utc = moment.astimezone(UTC)
    return datetime(utc.year, utc.month, utc.day, tzinfo=UTC)


def test_no_rows_means_no_usage(session: Session) -> None:
    usage = GeminiUsageRepository(session).usage(RATE_WINDOW)

    assert usage.calls_today == 0
    assert usage.calls_last_minute == 0
    assert usage.oldest_call_in_last_minute is None


def test_counts_calls_not_rows_and_uses_the_database_clock(session: Session) -> None:
    now = _db_now(session)
    today_start = _midnight_before(now)
    oldest_recent = now - timedelta(seconds=40)
    rows = [
        (5, today_start - timedelta(seconds=1)),  # yesterday
        (1, now - timedelta(minutes=2)),
        (2, oldest_recent),  # a repair: two calls on one row
        (1, now - timedelta(seconds=10)),
        (0, now - timedelta(seconds=5)),  # a cache copy costs nothing
    ]
    for calls, at in rows:
        _add(session, calls=calls, at=at)
    session.commit()

    usage = GeminiUsageRepository(session).usage(RATE_WINDOW)

    # Computed rather than fixed, so the test holds when it runs just after 00:00 UTC.
    assert usage.calls_today == sum(calls for calls, at in rows if at >= today_start)
    assert usage.calls_last_minute == 3
    assert usage.oldest_call_in_last_minute == oldest_recent
    assert usage.now >= now
    assert usage.next_utc_midnight == today_start + timedelta(days=1)
    assert usage.next_utc_midnight.utcoffset() == timedelta(0)


def test_day_boundary_is_utc_whatever_the_session_time_zone(session: Session) -> None:
    session.execute(text("SET TIME ZONE 'America/Los_Angeles'"))
    now = _db_now(session)

    usage = GeminiUsageRepository(session).usage(RATE_WINDOW)

    assert usage.next_utc_midnight == _midnight_before(now) + timedelta(days=1)


def _add_work_order_call(
    session: Session, *, calls: int, at: datetime, **overrides: object
) -> None:
    session.add(make_work_order_llm_call(gemini_calls=calls, created_at=at, **overrides))
    session.flush()


def test_work_order_calls_count_against_the_same_budget(session: Session) -> None:
    """Feature 8: drafts share the Gemini budget with extraction."""
    now = _db_now(session)
    _add(session, calls=1, at=now - timedelta(minutes=5))
    _add(session, calls=1, at=now - timedelta(minutes=3))
    _add_work_order_call(session, calls=1, at=now - timedelta(minutes=4))
    session.commit()

    usage = GeminiUsageRepository(session).usage(RATE_WINDOW)

    if _midnight_before(now) <= now - timedelta(minutes=5):
        assert usage.calls_today == 3
    assert usage.calls_last_minute == 0


def test_the_oldest_recent_call_is_found_across_both_tables(session: Session) -> None:
    now = _db_now(session)
    oldest = now - timedelta(seconds=50)
    _add(session, calls=1, at=now - timedelta(seconds=20))
    _add_work_order_call(session, calls=1, at=oldest)
    session.commit()

    usage = GeminiUsageRepository(session).usage(RATE_WINDOW)

    assert usage.calls_last_minute == 2
    assert usage.oldest_call_in_last_minute == oldest


def test_zero_call_and_soft_deleted_work_order_rows_are_not_counted(session: Session) -> None:
    now = _db_now(session)
    _add_work_order_call(session, calls=0, at=now - timedelta(seconds=10))
    _add_work_order_call(session, calls=1, at=now - timedelta(seconds=10), deleted_at=now)
    session.commit()

    usage = GeminiUsageRepository(session).usage(RATE_WINDOW)

    assert usage.calls_today == 0
    assert usage.calls_last_minute == 0
    assert usage.oldest_call_in_last_minute is None
