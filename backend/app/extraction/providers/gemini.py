"""Gemini through `google-genai`, with SDK retries off and errors mapped exactly.

The fallback rules (Feature 3 spec, "Model calls and fallback") need to tell a rate limit,
a server error, a bad request and a safety block apart, so this adapter never lets the SDK
retry and turns every failure into one typed error from `providers.base`.
"""

import math
import re
from typing import Any, Protocol

import httpx
from google import genai
from google.genai import errors, types

from app.domain.enums import ExtractionErrorCode
from app.extraction.providers.base import (
    EMBEDDING_DIMENSIONS,
    EmbeddingFailed,
    ModelAuthRejected,
    ModelError,
    ModelRateLimited,
    ModelReply,
    ModelRequest,
    ModelRequestRejected,
    ModelSafetyBlocked,
    ModelUnavailable,
)

_RATE_LIMIT_STATUS = "RESOURCE_EXHAUSTED"
_RETRY_INFO_TYPE = "type.googleapis.com/google.rpc.RetryInfo"
_ERROR_INFO_TYPE = "type.googleapis.com/google.rpc.ErrorInfo"
_AUTH_STATUS_CODES = frozenset({401, 403})
# Gemini answers a wrong key with 400 INVALID_ARGUMENT, so the reason tells it apart.
_API_KEY_INVALID = "API_KEY_INVALID"
_DURATION = re.compile(r"^(\d+(?:\.\d+)?)s$")
_SAFETY_FINISH_REASONS = frozenset(
    {
        types.FinishReason.SAFETY,
        types.FinishReason.PROHIBITED_CONTENT,
        types.FinishReason.BLOCKLIST,
        types.FinishReason.SPII,
        types.FinishReason.IMAGE_SAFETY,
    }
)


class GenaiModels(Protocol):
    """The part of `genai.Client().models` the adapters use; tests pass a stub."""

    def generate_content(
        self, *, model: str, contents: list[types.Content], config: types.GenerateContentConfig
    ) -> types.GenerateContentResponse: ...

    def embed_content(
        self, *, model: str, contents: str, config: types.EmbedContentConfig
    ) -> types.EmbedContentResponse: ...


def http_options(*, timeout_s: float) -> types.HttpOptions:
    return types.HttpOptions(
        timeout=int(timeout_s * 1000),  # the SDK takes milliseconds
        retry_options=types.HttpRetryOptions(attempts=1),
    )


def make_client(*, api_key: str, timeout_s: float) -> genai.Client:
    return genai.Client(api_key=api_key, http_options=http_options(timeout_s=timeout_s))


def _retry_delay_s(details: Any) -> float | None:
    error = details.get("error", details) if isinstance(details, dict) else {}
    for item in error.get("details", []) if isinstance(error, dict) else []:
        if isinstance(item, dict) and item.get("@type") == _RETRY_INFO_TYPE:
            match = _DURATION.match(str(item.get("retryDelay", "")))
            if match:
                return float(match.group(1))
    return None


def _error_reasons(details: Any) -> set[str]:
    error = details.get("error", details) if isinstance(details, dict) else {}
    return {
        str(item.get("reason"))
        for item in (error.get("details", []) if isinstance(error, dict) else [])
        if isinstance(item, dict) and item.get("@type") == _ERROR_INFO_TYPE
    }


def map_api_error(err: errors.APIError, *, model: str) -> ModelError:
    message = f"Gemini {err.code} {err.status}: {err.message}"
    if err.code == 429 or err.status == _RATE_LIMIT_STATUS:
        return ModelRateLimited(message, model=model, retry_after_s=_retry_delay_s(err.details))
    if err.code >= 500:
        return ModelUnavailable(message, model=model)
    if err.code in _AUTH_STATUS_CODES or _API_KEY_INVALID in _error_reasons(err.details):
        return ModelAuthRejected(message, model=model)
    return ModelRequestRejected(message, model=model)


def _map_transport_error(err: httpx.TransportError, *, model: str) -> ModelUnavailable:
    kind = "timed out" if isinstance(err, httpx.TimeoutException) else "connection failed"
    return ModelUnavailable(f"Gemini request {kind}: {err}", model=model)


class GeminiVisionModel:
    def __init__(self, models: GenaiModels, *, model: str, owner: object | None = None) -> None:
        self._models = models
        self._model = model
        # The genai client closes its HTTP connection when garbage-collected, and `models` doesn't
        # keep it alive: hold the client for as long as this adapter is used.
        self._owner = owner

    @property
    def model_name(self) -> str:
        return self._model

    def generate(self, request: ModelRequest) -> ModelReply:
        parts = [types.Part.from_text(text=request.user)]
        if request.photo is not None:
            parts.append(
                types.Part.from_bytes(
                    data=request.photo, mime_type=request.photo_mime_type or "image/jpeg"
                )
            )
        config = types.GenerateContentConfig(
            system_instruction=request.system,
            response_mime_type="application/json",
            response_schema=types.Schema.model_validate(request.response_schema),
            temperature=0,
        )
        try:
            response = self._models.generate_content(
                model=self._model,
                contents=[types.Content(role="user", parts=parts)],
                config=config,
            )
        except errors.APIError as err:
            raise map_api_error(err, model=self._model) from err
        except httpx.TransportError as err:
            raise _map_transport_error(err, model=self._model) from err
        self._raise_if_blocked(response)
        return ModelReply(text=_reply_text(response), model=self._model)

    def _raise_if_blocked(self, response: types.GenerateContentResponse) -> None:
        feedback = response.prompt_feedback
        if feedback is not None and feedback.block_reason is not None:
            raise ModelSafetyBlocked(
                f"Gemini blocked the prompt: {feedback.block_reason}", model=self._model
            )
        for candidate in response.candidates or []:
            if candidate.finish_reason in _SAFETY_FINISH_REASONS:
                raise ModelSafetyBlocked(
                    f"Gemini stopped the answer: {candidate.finish_reason}", model=self._model
                )


def _reply_text(response: types.GenerateContentResponse) -> str:
    # Reads the text parts directly; `response.text` logs a warning for non-text parts.
    candidates = response.candidates or []
    if not candidates or candidates[0].content is None:
        return ""
    return "".join(part.text or "" for part in candidates[0].content.parts or [])


class GeminiEmbedder:
    def __init__(self, models: GenaiModels, *, model: str, owner: object | None = None) -> None:
        self._models = models
        self._model = model
        # The genai client closes its HTTP connection when garbage-collected, and `models` doesn't
        # keep it alive: hold the client for as long as this adapter is used.
        self._owner = owner

    @property
    def model_name(self) -> str:
        return self._model

    def embed(self, text: str) -> list[float]:
        try:
            response = self._models.embed_content(
                model=self._model,
                contents=text,
                config=types.EmbedContentConfig(
                    output_dimensionality=EMBEDDING_DIMENSIONS,
                    task_type="SEMANTIC_SIMILARITY",
                ),
            )
        except errors.APIError as err:
            mapped = map_api_error(err, model=self._model)
            code = (
                mapped.code
                if isinstance(mapped, ModelAuthRejected)
                else ExtractionErrorCode.EMBEDDING_FAILED
            )
            raise EmbeddingFailed(
                str(mapped),
                self._model,
                code,
                rate_limited=isinstance(mapped, ModelRateLimited),
                retry_after_s=mapped.retry_after_s
                if isinstance(mapped, ModelRateLimited)
                else None,
            ) from err
        except httpx.TransportError as err:
            raise EmbeddingFailed(
                str(_map_transport_error(err, model=self._model)), self._model
            ) from err
        embeddings = response.embeddings or []
        values = list(embeddings[0].values or []) if embeddings else []
        if len(values) != EMBEDDING_DIMENSIONS:
            raise EmbeddingFailed(
                f"{self._model} returned {len(values)} dimensions, expected {EMBEDDING_DIMENSIONS}",
                self._model,
                ExtractionErrorCode.EMBEDDING_DIMENSION_MISMATCH,
            )
        # Google doesn't normalise embeddings truncated below 3072 dimensions.
        norm = math.sqrt(sum(v * v for v in values))
        if norm == 0:
            raise EmbeddingFailed(f"{self._model} returned an all-zero vector", self._model)
        return [v / norm for v in values]
