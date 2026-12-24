"""Which model answers a request, and how many Gemini calls that cost.

`StructuredExtractor` talks only to `ModelCaller`, and the manager embeds through
`EmbeddingCaller`. Live mode uses `ModelRouter` and `GuardedEmbedder` (the budget guard,
then Gemini; the Ollama fallback joins them in week 3). `SingleModelCaller` and
`SingleEmbeddingCaller` wrap one provider with no guard, for replay mode and tests.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.domain.enums import ExtractionPauseReason
from app.extraction.providers.base import (
    Embedder,
    EmbeddingFailed,
    ModelError,
    ModelReply,
    ModelRequest,
    VisionModel,
)


@dataclass(frozen=True, slots=True)
class RoutedReply:
    reply: ModelReply
    gemini_calls: int


class CallFailed(Exception):
    """No model produced a reply. `gemini_calls` still counts against the budget."""

    def __init__(self, cause: ModelError, *, gemini_calls: int) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.gemini_calls = gemini_calls


class ExtractionDeferred(Exception):
    """Gemini can't take the call now (the budget guard blocked it, or an embedding was
    rate-limited) and no other model can. The job waits until `resumes_at` without spending
    an attempt.

    The run may already have made calls before it was stopped (a first answer whose repair
    was blocked, a generation whose embedding was): `gemini_calls` counts them, so they
    still count against the budget, and `model` names the model that made them.

    `embedding_rate_limited` marks Gemini itself refusing an embedding (a 429), as opposed
    to our own budget guard: only those count toward `EMBEDDING_MAX_DEFERRALS`.
    """

    def __init__(
        self,
        reason: ExtractionPauseReason,
        resumes_at: datetime,
        *,
        gemini_calls: int = 0,
        model: str | None = None,
        embedding_rate_limited: bool = False,
    ) -> None:
        super().__init__(f"{reason} until {resumes_at.isoformat()}")
        self.reason = reason
        self.resumes_at = resumes_at
        self.gemini_calls = gemini_calls
        self.model = model
        self.embedding_rate_limited = embedding_rate_limited

    def after(self, prior_calls: int, *, model: str) -> "ExtractionDeferred":
        """The same deferral, adding the calls the run made before this one."""
        return ExtractionDeferred(
            self.reason,
            self.resumes_at,
            gemini_calls=prior_calls + self.gemini_calls,
            model=model,
            embedding_rate_limited=self.embedding_rate_limited,
        )


class ModelCaller(Protocol):
    def generate(self, request: ModelRequest, *, prefer: str | None = None) -> RoutedReply:
        """Answer `request`. `prefer` names the model that should answer a repair, so one
        row records one model. Raises CallFailed or ExtractionDeferred."""
        ...


class SingleModelCaller:
    def __init__(self, model: VisionModel, *, counts_as_gemini: bool = True) -> None:
        self._model = model
        self._gemini_calls_per_request = 1 if counts_as_gemini else 0

    def generate(self, request: ModelRequest, *, prefer: str | None = None) -> RoutedReply:
        try:
            reply = self._model.generate(request)
        except ModelError as err:
            raise CallFailed(err, gemini_calls=self._gemini_calls_per_request) from err
        return RoutedReply(reply=reply, gemini_calls=self._gemini_calls_per_request)


@dataclass(frozen=True, slots=True)
class RoutedEmbedding:
    vector: list[float]
    gemini_calls: int


class EmbeddingCallFailed(Exception):
    """The embedding failed. `gemini_calls` still counts against the budget."""

    def __init__(self, cause: EmbeddingFailed, *, gemini_calls: int) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.gemini_calls = gemini_calls


class EmbeddingCaller(Protocol):
    @property
    def model_name(self) -> str:
        """The name recorded in `report_extractions.embedding_model`."""
        ...

    def embed(self, text: str) -> RoutedEmbedding:
        """Raises EmbeddingCallFailed or ExtractionDeferred."""
        ...


class SingleEmbeddingCaller:
    def __init__(self, embedder: Embedder, *, counts_as_gemini: bool = True) -> None:
        self._embedder = embedder
        self._gemini_calls_per_request = 1 if counts_as_gemini else 0

    @property
    def model_name(self) -> str:
        return self._embedder.model_name

    def embed(self, text: str) -> RoutedEmbedding:
        try:
            vector = self._embedder.embed(text)
        except EmbeddingFailed as err:
            raise EmbeddingCallFailed(err, gemini_calls=self._gemini_calls_per_request) from err
        return RoutedEmbedding(vector=vector, gemini_calls=self._gemini_calls_per_request)
