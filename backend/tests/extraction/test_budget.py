from datetime import UTC, datetime, timedelta

from app.domain.enums import ExtractionPauseReason
from app.extraction.budget import BudgetDecision, BudgetGuard, GeminiUsage

NOW = datetime(2026, 12, 23, 15, 30, tzinfo=UTC)
MIDNIGHT = datetime(2026, 12, 24, tzinfo=UTC)
DAILY = 200
RPM = 8

guard = BudgetGuard(daily_budget=DAILY, rpm=RPM)


def _usage(*, today: int = 0, last_minute: int = 0, oldest: datetime | None = None) -> GeminiUsage:
    return GeminiUsage(
        calls_today=today,
        calls_last_minute=last_minute,
        oldest_call_in_last_minute=oldest,
        next_utc_midnight=MIDNIGHT,
        now=NOW,
    )


def test_under_both_limits_is_allowed() -> None:
    decision = guard.check(_usage(today=DAILY - 1, last_minute=RPM - 1, oldest=NOW))

    assert decision == BudgetDecision(allowed=True)


def test_daily_budget_reached_resumes_at_the_next_utc_midnight() -> None:
    decision = guard.check(_usage(today=DAILY))

    assert decision == BudgetDecision(
        allowed=False, reason=ExtractionPauseReason.DAILY_BUDGET, resumes_at=MIDNIGHT
    )


def test_daily_budget_overshot_is_still_blocked() -> None:
    assert not guard.check(_usage(today=DAILY + 3)).allowed


def test_per_minute_limit_resumes_when_the_oldest_call_ages_out() -> None:
    oldest = NOW - timedelta(seconds=45)

    decision = guard.check(_usage(today=10, last_minute=RPM, oldest=oldest))

    assert decision == BudgetDecision(
        allowed=False,
        reason=ExtractionPauseReason.RATE_LIMIT,
        resumes_at=oldest + timedelta(minutes=1),
    )


def test_daily_wins_when_both_limits_are_reached() -> None:
    decision = guard.check(_usage(today=DAILY, last_minute=RPM, oldest=NOW))

    assert decision.reason is ExtractionPauseReason.DAILY_BUDGET
    assert decision.resumes_at == MIDNIGHT


def test_per_minute_limit_without_an_oldest_call_waits_a_full_minute() -> None:
    # Can't happen with consistent counts, but the guard must never return a past resume time.
    decision = guard.check(_usage(last_minute=RPM, oldest=None))

    assert decision.resumes_at == NOW + timedelta(minutes=1)
