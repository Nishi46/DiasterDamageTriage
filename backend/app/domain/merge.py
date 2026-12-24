"""Merge engine types (Feature 5). Plain data only: `app/merge/` decides with them, the
repositories fill them, and `SpatialMergeManager` turns them into rows and evidence."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final

from app.domain.enums import EventKind
from app.domain.geo import LonLat

if TYPE_CHECKING:
    from app.config import Settings

_SECONDS_PER_HOUR: Final = 3600


class CreateReason(StrEnum):
    NO_CANDIDATE = "no_candidate"
    NO_LOCATION = "no_location"
    LOW_CONFIDENCE = "low_confidence"
    UNCLASSIFIED = "unclassified"
    NO_EMBEDDING = "no_embedding"
    SPLIT = "split"
    UNDO = "undo"


class FailedCheck(StrEnum):
    DAMAGE_TYPE = "damage_type"
    DISTANCE = "distance"
    TIME_WINDOW = "time_window"
    EMBEDDING_MODEL = "embedding_model"
    SIMILARITY = "similarity"
    BLOCKED = "blocked"


# The evidence names the first check a member fails, in this order.
FAILED_CHECK_ORDER: Final = tuple(FailedCheck)


@dataclass(frozen=True, slots=True)
class MergeThresholds:
    max_distance_m: float
    time_window_h: float
    min_similarity: float
    min_confidence: float
    allow_incident_merge: bool
    min_radius_m: float
    max_candidates: int  # a search limit, not a merge rule, so not in the evidence

    @classmethod
    def from_settings(cls, settings: "Settings") -> "MergeThresholds":
        return cls(
            max_distance_m=settings.merge_max_distance_m,
            time_window_h=settings.merge_time_window_h,
            min_similarity=settings.merge_min_similarity,
            min_confidence=settings.extraction_min_confidence,
            allow_incident_merge=settings.merge_allow_incident_merge,
            min_radius_m=settings.merge_min_radius_m,
            max_candidates=settings.merge_max_candidates,
        )

    @property
    def time_window_s(self) -> float:
        return self.time_window_h * _SECONDS_PER_HOUR

    def as_evidence(self) -> dict[str, float | bool]:
        """The values every event records, so Feature 9 can tune against them."""
        return {
            "max_distance_m": float(self.max_distance_m),
            "time_window_h": float(self.time_window_h),
            "min_similarity": float(self.min_similarity),
            "min_confidence": float(self.min_confidence),
            "allow_incident_merge": self.allow_incident_merge,
        }


@dataclass(frozen=True, slots=True)
class PlacementInput:
    """What `place` needs about the report: its effective location (R4) and the extraction
    it is being placed with. The extraction fields are None when there is none."""

    report_id: uuid.UUID
    extraction_id: uuid.UUID | None
    location: LonLat | None
    accuracy_m: float | None
    received_at: datetime
    damage_type: str | None
    confidence: float | None
    embedding_model: str | None
    has_embedding: bool


@dataclass(frozen=True, slots=True)
class MemberMatch:
    """One active member of an open incident, compared with the report being placed."""

    incident_id: uuid.UUID
    report_id: uuid.UUID
    distance_m: float
    time_gap_s: float  # absolute, from `received_at` (contracts R3)
    same_type: bool
    same_model: bool
    similarity: float | None  # None when the embedding models differ
    pair_blocked: bool


@dataclass(frozen=True, slots=True)
class CandidateIncident:
    incident_id: uuid.UUID
    active_count: int
    oldest_received_at: datetime  # an incident's age (R3), not `incidents.created_at`


@dataclass(frozen=True, slots=True)
class RankedCandidate:
    incident_id: uuid.UUID
    match: MemberMatch  # the passing member with the highest similarity


@dataclass(frozen=True, slots=True)
class RejectedMember:
    match: MemberMatch
    failed_check: FailedCheck


@dataclass(frozen=True, slots=True)
class Decision:
    """`winner` None means create a new incident (`nearest_rejected` says why)."""

    winner: RankedCandidate | None
    survivor_id: uuid.UUID | None
    absorbed_ids: tuple[uuid.UUID, ...]
    runner_up: RankedCandidate | None
    candidate_count: int
    nearest_rejected: RejectedMember | None


@dataclass(frozen=True, slots=True)
class SplitResult:
    source_incident_id: uuid.UUID
    created_incident_id: uuid.UUID
    merge_blocks_created: int


@dataclass(frozen=True, slots=True)
class UndoResult:
    source_incident_id: uuid.UUID
    target_incident_id: uuid.UUID
    restored: bool  # True when an absorbed incident was reopened
    report_ids_moved: tuple[uuid.UUID, ...]
    report_ids_skipped: tuple[uuid.UUID, ...]
    merge_blocks_created: int


@dataclass(frozen=True, slots=True)
class StoredEvent:
    id: uuid.UUID
    incident_id: uuid.UUID
    kind: EventKind
    evidence: dict[str, Any]
