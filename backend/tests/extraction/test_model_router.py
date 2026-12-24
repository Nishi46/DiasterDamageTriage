from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import ExtractionErrorCode, ExtractionPauseReason
from app.extraction.budget import RATE_WINDOW, BudgetGuard, GeminiUsage
from app.extraction.model_calls import CallFailed, EmbeddingCallFailed, ExtractionDeferred
from app.extraction.model_router import GuardedEmbedder, ModelRouter
from app.extraction.providers.base import (
    EmbeddingFailed,
    ModelAuthRejected,
    ModelError,
    ModelRateLimited,
    ModelRequest,
    ModelRequestRejected,
    ModelUnavailable,
)
from tests.extraction.fakes import VALID_OUTPUT, FakeEmbedder, FakeVisionModel

GEMINI = "gemini-3.5-flash-lite"
NOW = datetime(2026, 12, 23, 15, 30, tzinfo=UTC)
MIDNIGHT = datetime(2026, 12, 24, tzinfo=UTC)
DAILY = 10
RPM = 3
REQUEST = ModelRequest(system="s", user="u", response_schema={})


class UsageScript:
    def __init__(self, *usages: GeminiUsage) -> None:
        self._usages = list(usages)
        self.reads = 0

    def __call__(self) -> GeminiUsage:
        self.reads += 1
        return self._usages[min(self.reads, len(self._usages)) - 1]


def _usage(*, today: int = 0, last_minute: int = 0, oldest: datetime | None = None) -> GeminiUsage:
    return GeminiUsage(
        calls_today=today,
        calls_last_minute=last_minute,
        oldest_call_in_last_minute=oldest,
        next_utc_midnight=MIDNIGHT,
        now=NOW,
    )


def _router(model: FakeVisionModel, usage: UsageScript) -> ModelRouter:
    return ModelRouter(gemini=model, guard=BudgetGuard(daily_budget=DAILY, rpm=RPM), usage=usage)


def test_under_budget_gemini_answers_and_costs_one_call() -> None:
    model = FakeVisionModel(model_name=GEMINI)
    usage = UsageScript(_usage(today=DAILY - 1))

    routed = _router(model, usage).generate(REQUEST)

    assert routed.reply.model == GEMINI
    assert routed.gemini_calls == 1
    assert len(model.calls) == 1
    assert usage.reads == 1


def test_daily_budget_reached_defers_to_midnight_without_calling_gemini() -> None:
    model = FakeVisionModel(model_name=GEMINI)

    with pytest.raises(ExtractionDeferred) as caught:
        _router(model, UsageScript(_usage(today=DAILY))).generate(REQUEST)

    assert caught.value.reason is ExtractionPauseReason.DAILY_BUDGET
    assert caught.value.resumes_at == MIDNIGHT
    assert model.calls == []


def test_per_minute_limit_defers_until_the_oldest_call_ages_out() -> None:
    model = FakeVisionModel(model_name=GEMINI)
    oldest = NOW - timedelta(seconds=20)

    with pytest.raises(ExtractionDeferred) as caught:
        _router(model, UsageScript(_usage(last_minute=RPM, oldest=oldest))).generate(REQUEST)

    assert caught.value.reason is ExtractionPauseReason.RATE_LIMIT
    assert caught.value.resumes_at == oldest + timedelta(minutes=1)
    assert model.calls == []


@pytest.mark.parametrize(
    "error",
    [
        ModelRateLimited("429", model=GEMINI),
        ModelUnavailable("503", model=GEMINI),
        ModelRequestRejected("400", model=GEMINI),
        ModelAuthRejected("403", model=GEMINI),
    ],
    ids=lambda e: type(e).__name__,
)
def test_a_gemini_error_fails_the_call_and_still_counts_it(error: ModelError) -> None:
    # No fallback until Ollama arrives (week 3), so every Gemini error ends the call.
    model = FakeVisionModel([error], model_name=GEMINI)

    with pytest.raises(CallFailed) as caught:
        _router(model, UsageScript(_usage())).generate(REQUEST)

    assert caught.value.cause is error
    assert caught.value.gemini_calls == 1


def test_the_budget_is_checked_before_every_call() -> None:
    # The repair call is a second Gemini call, so it is guarded too.
    model = FakeVisionModel([VALID_OUTPUT, VALID_OUTPUT], model_name=GEMINI)
    usage = UsageScript(_usage(today=DAILY - 1), _usage(today=DAILY))
    router = _router(model, usage)

    router.generate(REQUEST)
    with pytest.raises(ExtractionDeferred):
        router.generate(REQUEST, prefer=GEMINI)

    assert usage.reads == 2
    assert len(model.calls) == 1


# Embeddings go through the same guard and count against the same budget.


MAX_RETRY_DELAY = timedelta(hours=1)


def _embedder(embedder: FakeEmbedder, usage: UsageScript) -> GuardedEmbedder:
    return GuardedEmbedder(
        gemini=embedder,
        guard=BudgetGuard(daily_budget=DAILY, rpm=RPM),
        usage=usage,
        max_retry_delay=MAX_RETRY_DELAY,
    )


def test_an_embedding_under_budget_costs_one_call() -> None:
    fake = FakeEmbedder()

    routed = _embedder(fake, UsageScript(_usage(today=DAILY - 1))).embed("tree down")

    assert len(routed.vector) == 768
    assert routed.gemini_calls == 1
    assert fake.calls == ["tree down"]


def test_an_embedding_over_budget_defers_without_calling() -> None:
    fake = FakeEmbedder()

    with pytest.raises(ExtractionDeferred) as caught:
        _embedder(fake, UsageScript(_usage(today=DAILY))).embed("tree down")

    assert caught.value.reason is ExtractionPauseReason.DAILY_BUDGET
    assert caught.value.resumes_at == MIDNIGHT
    assert caught.value.gemini_calls == 0
    assert fake.calls == []


def test_an_embedding_rate_limit_defers_and_counts_the_call() -> None:
    limited = EmbeddingFailed("Gemini 429", "gemini-embedding-001", rate_limited=True)
    fake = FakeEmbedder(error=limited)

    with pytest.raises(ExtractionDeferred) as caught:
        _embedder(fake, UsageScript(_usage())).embed("tree down")

    assert caught.value.reason is ExtractionPauseReason.RATE_LIMIT
    assert caught.value.resumes_at == NOW + RATE_WINDOW
    assert caught.value.gemini_calls == 1
    assert caught.value.embedding_rate_limited


@pytest.mark.parametrize(
    ("retry_after_s", "wait"),
    [
        (120.5, timedelta(seconds=120.5)),
        # Never sooner than our own rate window, never later than the setting.
        (0, RATE_WINDOW),
        (45.5, RATE_WINDOW),
        (-5, RATE_WINDOW),
        (10**9, MAX_RETRY_DELAY),
        (1e20, MAX_RETRY_DELAY),
    ],
)
def test_an_embedding_rate_limit_waits_for_geminis_retry_delay_within_bounds(
    retry_after_s: float, wait: timedelta
) -> None:
    limited = EmbeddingFailed(
        "Gemini 429", "gemini-embedding-001", rate_limited=True, retry_after_s=retry_after_s
    )
    fake = FakeEmbedder(error=limited)

    with pytest.raises(ExtractionDeferred) as caught:
        _embedder(fake, UsageScript(_usage())).embed("tree down")

    assert caught.value.resumes_at == NOW + wait
    assert caught.value.embedding_rate_limited


def test_a_budget_block_is_not_an_embedding_rate_limit() -> None:
    with pytest.raises(ExtractionDeferred) as caught:
        _embedder(FakeEmbedder(), UsageScript(_usage(today=DAILY))).embed("tree down")

    assert not caught.value.embedding_rate_limited


def test_another_embedding_failure_fails_and_counts_the_call() -> None:
    fake = FakeEmbedder(fail=True)

    with pytest.raises(EmbeddingCallFailed) as caught:
        _embedder(fake, UsageScript(_usage())).embed("tree down")

    assert caught.value.gemini_calls == 1
    assert caught.value.cause.code is ExtractionErrorCode.EMBEDDING_FAILED
