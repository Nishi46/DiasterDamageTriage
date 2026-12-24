"""Scripted providers. No test ever calls a real model API."""

import hashlib
import json
import math
import uuid
from collections.abc import Callable, Iterable, Sequence
from typing import Any, Final

from sqlalchemy.orm import Session

from app.domain.enums import Actor, EventKind
from app.domain.merge import SplitResult, UndoResult
from app.domain.placement import PlacementResult, is_low_confidence
from app.extraction.providers.base import (
    EMBEDDING_DIMENSIONS,
    EmbeddingFailed,
    ModelReply,
    ModelRequest,
)
from app.managers.placement_protocols import PriorityManager
from app.media.store import MediaNotFound
from app.repositories.extraction_repository import ExtractionRepository
from app.repositories.incident_repository import IncidentRepository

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
        error: EmbeddingFailed | None = None,
    ) -> None:
        self._model_name = model_name
        self._fail = fail
        self._error = error
        self._dimensions = dimensions
        self.calls: list[str] = []

    @property
    def model_name(self) -> str:
        return self._model_name

    def embed(self, text: str) -> list[float]:
        self.calls.append(text)
        if self._error is not None:
            raise self._error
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


STANDALONE_MIN_RADIUS_M: Final = 10.0


class UnrankedPriority:
    """Ranks nothing: incidents keep priority NULL ("Not ranked yet"). For tests that
    aren't about ranking; the rule-based manager is tested in tests/test_priority_*.py."""

    def recalculate(self, session: Session, incident_ids: Sequence[uuid.UUID]) -> None:
        return None


class StandaloneMergeManager:
    """A merge manager that never merges: every report becomes its own incident.

    The extraction tests use it so they keep testing extraction, not merging; N reports
    with the same text would otherwise merge into one incident. A low-confidence extraction
    (D9) is placed unclassified with `low_confidence` and the confidence as evidence.
    """

    def __init__(self, *, min_confidence: float, priority: PriorityManager) -> None:
        self._min_confidence = min_confidence
        self._priority = priority

    def place(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult:
        incidents = IncidentRepository(session)
        existing = incidents.active_incident_for_report(report_id)
        if existing is not None:
            return PlacementResult(
                incident_id=existing, event_kind=EventKind.CREATE, already_placed=True
            )

        damage_type = None
        evidence: dict[str, Any] = {"reason": "unclassified"}
        if extraction_id is not None:
            extraction = ExtractionRepository(session).by_id(extraction_id)
            if extraction is None:
                raise LookupError(f"No succeeded extraction {extraction_id}")
            confidence = extraction.output.confidence
            if is_low_confidence(confidence, self._min_confidence):
                evidence = {"reason": "low_confidence", "confidence": confidence}
            else:
                damage_type = extraction.output.damage_type.value
                evidence = {"reason": "standalone_placeholder"}
        location = incidents.effective_location(report_id)
        radius_m = None
        if location is not None:
            radius_m = max(location.accuracy_m or 0.0, STANDALONE_MIN_RADIUS_M)

        incident_id = incidents.insert_incident(
            damage_type=damage_type,
            centroid=None if location is None else location.point,
            radius_m=radius_m,
            report_count=1,
        )
        event_id = incidents.insert_event(
            incident_id, kind=EventKind.CREATE, actor=Actor.SYSTEM, evidence=evidence
        )
        incidents.insert_link(report_id, incident_id, added_by_event_id=event_id)
        self._priority.recalculate(session, [incident_id])
        return PlacementResult(
            incident_id=incident_id, event_kind=EventKind.CREATE, already_placed=False
        )

    def split(
        self,
        session: Session,
        *,
        incident_id: uuid.UUID,
        report_ids: Sequence[uuid.UUID],
        actor: Actor,
        actor_name: str | None = None,
        expected_version: int | None = None,
    ) -> SplitResult:
        raise AssertionError("the extraction tests never split")

    def undo(
        self,
        session: Session,
        *,
        incident_id: uuid.UUID,
        event_id: uuid.UUID,
        actor: Actor,
        actor_name: str | None = None,
        expected_version: int | None = None,
    ) -> UndoResult:
        raise AssertionError("the extraction tests never undo")
