"""The hand-off from extraction to incident placement (Feature 3 spec, "Hand-off").

The worker calls `IncidentPipeline.place_report` inside the transaction that saves the
extraction. Features 5 and 6 replace the placeholder `MergeManager` and `PriorityManager`
in `app/worker/wiring.py`; the worker itself doesn't change.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.orm import Session

from app.domain.enums import EventKind, LocationSource
from app.domain.geo import LonLat


@dataclass(frozen=True, slots=True)
class PlacementResult:
    incident_id: uuid.UUID
    event_kind: EventKind  # create | merge
    already_placed: bool  # the report already had an active link; nothing was written


@dataclass(frozen=True, slots=True)
class EffectiveLocation:
    point: LonLat
    accuracy_m: float | None
    source: LocationSource


class IncidentPipeline(Protocol):
    def place_report(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult:
        """Place the report in an incident. `extraction_id=None` places it unclassified
        after its final failed attempt. Runs in the caller's transaction; never commits."""
        ...


class MergeManager(Protocol):
    def place(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult: ...


class PriorityManager(Protocol):
    def recalculate(self, session: Session, incident_ids: Sequence[uuid.UUID]) -> None: ...
