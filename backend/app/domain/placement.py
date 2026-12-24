"""The hand-off from extraction to incident placement (Feature 3 spec, "Hand-off").

Plain result types only. The session-taking protocols (`IncidentPipeline`, `MergeManager`,
`PriorityManager`) live in `app/managers/placement_protocols.py`, so the domain never
depends on SQLAlchemy.
"""

import uuid
from dataclasses import dataclass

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


def is_low_confidence(confidence: float, min_confidence: float) -> bool:
    """D9: below `EXTRACTION_MIN_CONFIDENCE` the extraction's type isn't trusted, so the
    report is placed unclassified. Exactly at the threshold keeps the type."""
    return confidence < min_confidence
