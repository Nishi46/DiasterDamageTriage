"""The provider contract: a vision model that answers in JSON, and a text embedder.

Adapters turn every SDK or HTTP failure into one of the typed errors below and never
retry on their own: retries belong to the queue's backoff, fallback to the caller.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.domain.enums import ExtractionErrorCode

EMBEDDING_DIMENSIONS = 768


@dataclass(frozen=True, slots=True)
class ModelRequest:
    system: str
    user: str
    response_schema: dict[str, Any]
    photo: bytes | None = None
    photo_mime_type: str | None = None


@dataclass(frozen=True, slots=True)
class ModelReply:
    text: str
    model: str


class VisionModel(Protocol):
    @property
    def model_name(self) -> str:
        """The name recorded in `report_extractions.model`."""
        ...

    def generate(self, request: ModelRequest) -> ModelReply: ...


class Embedder(Protocol):
    @property
    def model_name(self) -> str:
        """The name recorded in `report_extractions.embedding_model`."""
        ...

    def embed(self, text: str) -> list[float]:
        """A vector of EMBEDDING_DIMENSIONS floats; raises EmbeddingFailed otherwise."""
        ...


class ModelError(Exception):
    """A provider call failed. `code` is the attempt's error code."""

    code: ExtractionErrorCode = ExtractionErrorCode.NO_MODEL_AVAILABLE

    def __init__(self, message: str, *, model: str) -> None:
        super().__init__(message)
        self.model = model


class ModelRateLimited(ModelError):
    """429 or RESOURCE_EXHAUSTED. A fallback may answer instead."""

    def __init__(self, message: str, *, model: str, retry_after_s: float | None = None) -> None:
        super().__init__(message, model=model)
        self.retry_after_s = retry_after_s


class ModelUnavailable(ModelError):
    """5xx, timeout or connection failure. A fallback may answer instead."""


class ModelRequestRejected(ModelError):
    """Any other 4xx: our request is wrong, so no fallback is tried."""

    code = ExtractionErrorCode.MODEL_REQUEST_REJECTED


class ModelAuthRejected(ModelRequestRejected):
    """The provider rejected our API key (401, 403, or 400 API_KEY_INVALID). No retry can
    succeed until the key is fixed, so the job fails at once."""

    code = ExtractionErrorCode.MODEL_AUTH_REJECTED


class ModelSafetyBlocked(ModelError):
    """The provider refused on safety grounds. No fallback is tried."""

    code = ExtractionErrorCode.SAFETY_BLOCKED


@dataclass(eq=False)
class EmbeddingFailed(Exception):
    message: str
    model: str
    code: ExtractionErrorCode = field(default=ExtractionErrorCode.EMBEDDING_FAILED)
    # 429 or RESOURCE_EXHAUSTED: the router defers the job instead of failing the attempt,
    # by Gemini's `retryDelay` when the error carries one.
    rate_limited: bool = False
    retry_after_s: float | None = None

    def __post_init__(self) -> None:
        super().__init__(self.message)
