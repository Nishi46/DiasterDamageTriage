"""Scripted providers. No test ever calls a real model API."""

import hashlib
import json
import math
from collections.abc import Callable, Iterable
from typing import Any

from app.extraction.providers.base import (
    EMBEDDING_DIMENSIONS,
    EmbeddingFailed,
    ModelReply,
    ModelRequest,
)
from app.media.store import MediaNotFound

VALID_OUTPUT: dict[str, Any] = {
    "damage_type": "fallen_tree",
    "severity": "high",
    "hazards": {
        "road_blocked": True,
        "live_wire": False,
        "structure_hit": False,
        "vehicle_involved": False,
        "water_depth": "none",
    },
    "summary": "Large oak across both lanes of Maple St near the school.",
    "location_hint": "near the school on Maple",
    "people_in_danger": False,
    "confidence": 0.86,
}

Script = str | dict[str, Any] | BaseException | Callable[[ModelRequest], str]


class FakeVisionModel:
    """Answers each call with the next scripted item: a reply text, an output dict
    (sent as JSON), an exception to raise, or a callable given the request."""

    def __init__(
        self, script: Iterable[Script] | None = None, *, model_name: str = "fake-vision"
    ) -> None:
        self._script = list(script) if script is not None else [VALID_OUTPUT]
        self._repeat_last = script is None
        self._model_name = model_name
        self.calls: list[ModelRequest] = []

    @property
    def model_name(self) -> str:
        return self._model_name

    def generate(self, request: ModelRequest) -> ModelReply:
        self.calls.append(request)
        if not self._script:
            raise AssertionError("FakeVisionModel called more times than scripted")
        item = self._script[0] if self._repeat_last else self._script.pop(0)
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            item = item(request)
        text = item if isinstance(item, str) else json.dumps(item)
        return ModelReply(text=text, model=self._model_name)


def deterministic_vector(text: str, dimensions: int = EMBEDDING_DIMENSIONS) -> list[float]:
    digest = hashlib.sha256(text.encode()).digest()
    raw = [((digest[i % len(digest)] + i) % 251) / 251 + 0.001 for i in range(dimensions)]
    norm = math.sqrt(sum(v * v for v in raw))
    return [v / norm for v in raw]


class FakeEmbedder:
    def __init__(
        self,
        *,
        model_name: str = "gemini-embedding-001",
        fail: bool = False,
        dimensions: int = EMBEDDING_DIMENSIONS,
    ) -> None:
        self._model_name = model_name
        self._fail = fail
        self._dimensions = dimensions
        self.calls: list[str] = []

    @property
    def model_name(self) -> str:
        return self._model_name

    def embed(self, text: str) -> list[float]:
        self.calls.append(text)
        if self._fail:
            raise EmbeddingFailed("fake embedder told to fail", model=self._model_name)
        return deterministic_vector(text, self._dimensions)


class MemoryMediaStore:
    """Protocol-typed in-memory stand-in for `MediaStore`."""

    def __init__(self, objects: dict[str, bytes] | None = None) -> None:
        self.objects = dict(objects or {})
        self.gets: list[str] = []

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = data

    def get(self, key: str) -> bytes:
        self.gets.append(key)
        try:
            return self.objects[key]
        except KeyError as err:
            raise MediaNotFound(key) from err

    def get_url(self, key: str) -> str:
        return f"/media/{key}"

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)
