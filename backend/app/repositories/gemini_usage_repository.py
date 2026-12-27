"""Gemini calls already spent, for the budget guard.

Sums `report_extractions.gemini_calls` (a repair counts twice; cache copies and replayed
rows count zero) and `work_order_llm_calls.gemini_calls` (Feature 8's description calls,
which share the same free-tier budget), so the count holds across processes and restarts.
Every time is the database's clock. Calls still in flight aren't committed yet, so the
guard can overshoot by about the number of concurrent calls; the defaults leave room.
"""

from datetime import UTC, timedelta

from sqlalchemy import DateTime, Interval, func, literal, select, type_coerce, union_all
from sqlalchemy.orm import Session

from app.extraction.budget import GeminiUsage
from app.models.reports import ReportExtraction
from app.models.work_orders import WorkOrderLlmCall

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
        since = func.least(today_start, window_start)
        calls = union_all(
            select(
                ReportExtraction.created_at.label("created_at"),
                ReportExtraction.gemini_calls.label("calls"),
            ).where(ReportExtraction.gemini_calls > 0, ReportExtraction.created_at >= since),
            select(
                WorkOrderLlmCall.created_at.label("created_at"),
                WorkOrderLlmCall.gemini_calls.label("calls"),
            ).where(
                WorkOrderLlmCall.gemini_calls > 0,
                WorkOrderLlmCall.created_at >= since,
                WorkOrderLlmCall.deleted_at.is_(None),
            ),
        ).subquery("calls")
        created_at = calls.c.created_at
        in_window = created_at > window_start
        row = self._session.execute(
            select(
                now.label("now"),
                today_start.label("today_start"),
                func.coalesce(func.sum(calls.c.calls).filter(created_at >= today_start), 0).label(
                    "today"
                ),
                func.coalesce(func.sum(calls.c.calls).filter(in_window), 0).label("last_minute"),
                func.min(created_at).filter(in_window).label("oldest"),
            ).select_from(calls)
        ).one()
        return GeminiUsage(
            calls_today=int(row.today),
            calls_last_minute=int(row.last_minute),
            oldest_call_in_last_minute=row.oldest.astimezone(UTC) if row.oldest else None,
            next_utc_midnight=row.today_start.astimezone(UTC) + timedelta(days=1),
            now=row.now.astimezone(UTC),
        )
