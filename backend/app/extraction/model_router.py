"""Live-mode model routing: the budget guard, then Gemini.

Week 2 has one provider. Ollama (week 3) slots in at the two marked points: when the guard
blocks Gemini, and when Gemini fails in a way a fallback may answer (429, 5xx, timeout).
Until then, a blocked budget defers the job and every Gemini generation error fails the
call. Embeddings pass the same guard and count against the same budget; a rate-limited
embedding defers the job too (by Gemini's retry delay when it gives one), since the
generation it follows has already been paid for.
"""

from collections.abc import Callable
from datetime import timedelta

from app.domain.enums import ExtractionPauseReason
from app.extraction.budget import RATE_WINDOW, BudgetDecision, BudgetGuard, GeminiUsage
from app.extraction.model_calls import (
    CallFailed,
    EmbeddingCallFailed,
    ExtractionDeferred,
    RoutedEmbedding,
    RoutedReply,
)
from app.extraction.providers.base import (
    Embedder,
    EmbeddingFailed,
    ModelError,
    ModelRequest,
    VisionModel,
)

UsageReader = Callable[[], GeminiUsage]

# Each Gemini request is one call against the free-tier budget, failed or not.
_CALLS_PER_REQUEST = 1


class ModelRouter:
    def __init__(self, *, gemini: VisionModel, guard: BudgetGuard, usage: UsageReader) -> None:
        self._gemini = gemini
        self._guard = guard
        self._usage = usage

    def generate(self, request: ModelRequest, *, prefer: str | None = None) -> RoutedReply:
        # `prefer` keeps a repair on the model that answered first. With Gemini the only
        # provider it can only name Gemini; it starts to matter when Ollama joins.
        decision = self._guard.check(self._usage())
        if not decision.allowed:
            raise self._blocked(decision)
        try:
            reply = self._gemini.generate(request)
        except ModelError as err:
            # Week 3: a ModelRateLimited or ModelUnavailable falls back to Ollama here.
            raise CallFailed(err, gemini_calls=_CALLS_PER_REQUEST) from err
        return RoutedReply(reply=reply, gemini_calls=_CALLS_PER_REQUEST)

    @staticmethod
    def _blocked(decision: BudgetDecision) -> ExtractionDeferred:
        # Week 3: when Ollama is reachable it answers instead, and nothing is deferred.
        return _deferral(decision)


class GuardedEmbedder:
    def __init__(
        self,
        *,
        gemini: Embedder,
        guard: BudgetGuard,
        usage: UsageReader,
        max_retry_delay: timedelta,
    ) -> None:
        self._gemini = gemini
        self._guard = guard
        self._usage = usage
        self._max_retry_delay = max_retry_delay

    @property
    def model_name(self) -> str:
        return self._gemini.model_name

    def embed(self, text: str) -> RoutedEmbedding:
        usage = self._usage()
        decision = self._guard.check(usage)
        if not decision.allowed:
            raise _deferral(decision)
        try:
            vector = self._gemini.embed(text)
        except EmbeddingFailed as err:
            if err.rate_limited:
                wait = self._retry_wait(err.retry_after_s)
                raise ExtractionDeferred(
                    ExtractionPauseReason.RATE_LIMIT,
                    usage.now + wait,
                    gemini_calls=_CALLS_PER_REQUEST,
                    embedding_rate_limited=True,
                ) from err
            raise EmbeddingCallFailed(err, gemini_calls=_CALLS_PER_REQUEST) from err
        return RoutedEmbedding(vector=vector, gemini_calls=_CALLS_PER_REQUEST)

    def _retry_wait(self, retry_after_s: float | None) -> timedelta:
        """Gemini's retry delay, kept between our own rate window (sooner would only hit the
        429 again) and the configured cap (a bogus huge delay would park the job)."""
        if retry_after_s is None:
            return RATE_WINDOW
        # Clamped in seconds: timedelta overflows on an absurd value such as 1e20.
        lower_s = RATE_WINDOW.total_seconds()
        upper_s = max(self._max_retry_delay.total_seconds(), lower_s)
        return timedelta(seconds=min(max(retry_after_s, lower_s), upper_s))


def _deferral(decision: BudgetDecision) -> ExtractionDeferred:
    if decision.reason is None or decision.resumes_at is None:
        raise ValueError(f"A blocking budget decision needs a reason and a time: {decision}")
    return ExtractionDeferred(decision.reason, decision.resumes_at)
