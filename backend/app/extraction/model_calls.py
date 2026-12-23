"""Which model answers a request, and how many Gemini calls that cost.

`StructuredExtractor` talks only to `ModelCaller`. Week 1 has one provider, so
`SingleModelCaller` wraps the Gemini adapter directly. The week-2 `ModelRouter`
(budget guard, Ollama fallback) implements the same protocol, so callers don't change.
"""

from dataclasses import dataclass
from typing import Protocol

from app.extraction.providers.base import ModelError, ModelReply, ModelRequest, VisionModel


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


class ModelCaller(Protocol):
    def generate(self, request: ModelRequest, *, prefer: str | None = None) -> RoutedReply:
        """Answer `request`. `prefer` names the model that should answer a repair, so one
        row records one model. Raises CallFailed."""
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
