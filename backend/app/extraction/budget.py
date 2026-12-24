"""The Gemini free-tier budget guard: a pure decision over a usage snapshot.

The snapshot comes from the database (`GeminiUsageRepository`), so the limits hold across
worker processes and restarts. Every time in it is the database's clock.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from app.domain.enums import ExtractionPauseReason

# The per-minute limit is counted over this sliding window (it is what "per minute" means).
RATE_WINDOW: Final = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class GeminiUsage:
    calls_today: int  # since 00:00 UTC
    calls_last_minute: int  # within RATE_WINDOW of `now`
    oldest_call_in_last_minute: datetime | None
    next_utc_midnight: datetime
    now: datetime


@dataclass(frozen=True, slots=True)
class BudgetDecision:
    allowed: bool
    reason: ExtractionPauseReason | None = None
    resumes_at: datetime | None = None


ALLOWED = BudgetDecision(allowed=True)


class BudgetGuard:
    def __init__(self, *, daily_budget: int, rpm: int) -> None:
        self._daily_budget = daily_budget
        self._rpm = rpm

    def check(self, usage: GeminiUsage) -> BudgetDecision:
        # The daily limit wins: it blocks for longer, and the pause should say so.
        if usage.calls_today >= self._daily_budget:
            return BudgetDecision(
                allowed=False,
                reason=ExtractionPauseReason.DAILY_BUDGET,
                resumes_at=usage.next_utc_midnight,
            )
        if usage.calls_last_minute >= self._rpm:
            oldest = usage.oldest_call_in_last_minute or usage.now
            return BudgetDecision(
                allowed=False,
                reason=ExtractionPauseReason.RATE_LIMIT,
                resumes_at=oldest + RATE_WINDOW,
            )
        return ALLOWED
