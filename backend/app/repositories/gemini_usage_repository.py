"""Gemini calls already spent, for the budget guard.

Sums `report_extractions.gemini_calls` (a repair counts twice; cache copies and replayed
rows count zero), so the count holds across worker processes and restarts. Every time is
the database's clock. Calls still in flight aren't committed yet, so the guard can
overshoot by about the number of concurrent jobs; the defaults leave room for that.
"""

from datetime import UTC, timedelta

from sqlalchemy import DateTime, Interval, func, literal, select, type_coerce
from sqlalchemy.orm import Session

from app.extraction.budget import GeminiUsage
from app.models.reports import ReportExtraction

_TIMESTAMPTZ = DateTime(timezone=True)


class GeminiUsageRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def usage(self, window: timedelta) -> GeminiUsage:
        now = func.now()
        # timezone('UTC', timestamptz) gives UTC wall time; truncating it and converting back
        # gives today's 00:00 UTC as a timestamptz, whatever the session's TimeZone.
        today_start = type_coerce(
            func.timezone("UTC", func.date_trunc("day", func.timezone("UTC", now))), _TIMESTAMPTZ
        )
        window_start = now - literal(window, Interval())
        created_at = ReportExtraction.created_at
        calls = ReportExtraction.gemini_calls
        in_window = created_at > window_start
        row = self._session.execute(
            select(
                now.label("now"),
                today_start.label("today_start"),
                func.coalesce(func.sum(calls).filter(created_at >= today_start), 0).label("today"),
                func.coalesce(func.sum(calls).filter(in_window), 0).label("last_minute"),
                func.min(created_at).filter(in_window).label("oldest"),
            ).where(calls > 0, created_at >= func.least(today_start, window_start))
        ).one()
        return GeminiUsage(
            calls_today=int(row.today),
            calls_last_minute=int(row.last_minute),
            oldest_call_in_last_minute=row.oldest.astimezone(UTC) if row.oldest else None,
            next_utc_midnight=row.today_start.astimezone(UTC) + timedelta(days=1),
            now=row.now.astimezone(UTC),
        )
