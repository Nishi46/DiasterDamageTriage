"""The dispatcher's read model of incidents: filters, sort, priority bands and result rows.

Bands are presentation only (the server never re-ranks), but `/incidents/list` returns
`priority_band`, so the boundaries live here as well as in `frontend/src/lib/priority.ts`.
Both test suites share one boundary table; change the two constants together.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Final, Literal, Protocol

from app.domain.enums import DamageType, IncidentStatus, LocationSource

BAND_HIGH_MIN: Final = 70
BAND_MEDIUM_MIN: Final = 40
PRIORITY_MIN: Final = 0
PRIORITY_MAX: Final = 100
DEFAULT_MAX_SCORE: Final = 100

# Filter value meaning "damage_type IS NULL" (the extraction couldn't classify the incident).
UNCLASSIFIED: Final = "unclassified"
DamageTypeFilter = DamageType | Literal["unclassified"]


class PriorityBand(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


def priority_band(priority: int | None) -> PriorityBand | None:
    """None means "not ranked yet" (priority is NULL until Feature 6 scores the incident)."""
    if priority is None:
        return None
    if priority >= BAND_HIGH_MIN:
        return PriorityBand.HIGH
    if priority >= BAND_MEDIUM_MIN:
        return PriorityBand.MEDIUM
    return PriorityBand.LOW


@dataclass(frozen=True, slots=True)
class PriorityReason:
    code: str
    label: str
    points: int


def is_capped(reasons: Sequence[PriorityReason], max_score: int) -> bool:
    return sum(reason.points for reason in reasons) > max_score


class PriorityScale(Protocol):
    """Feature 6 provides the real scale from its rules file and swaps it in `deps.py`."""

    def max_score(self) -> int: ...


@dataclass(frozen=True, slots=True)
class DefaultPriorityScale:
    score: int = DEFAULT_MAX_SCORE

    def max_score(self) -> int:
        return self.score


@dataclass(frozen=True, slots=True)
class IncidentFilter:
    damage_types: tuple[DamageTypeFilter, ...] = ()  # empty means every type
    statuses: tuple[IncidentStatus, ...] = (IncidentStatus.OPEN,)
    min_priority: int | None = None
    # With min_priority set, unranked (NULL priority) incidents are hidden unless this is True.
    # With no min_priority they're always included, sorted last.
    include_unranked: bool = False

    def __post_init__(self) -> None:
        if self.min_priority is not None and not (
            PRIORITY_MIN <= self.min_priority <= PRIORITY_MAX
        ):
            raise ValueError(f"min_priority must be {PRIORITY_MIN}-{PRIORITY_MAX}")


class SortField(StrEnum):
    PRIORITY = "priority"
    UPDATED_AT = "updated_at"
    CREATED_AT = "created_at"


class SortDirection(StrEnum):
    ASC = "asc"
    DESC = "desc"


@dataclass(frozen=True, slots=True)
class IncidentSort:
    field: SortField = SortField.PRIORITY
    direction: SortDirection = SortDirection.DESC


@dataclass(frozen=True, slots=True)
class LatLon:
    lat: float
    lon: float


@dataclass(frozen=True, slots=True)
class IncidentRow:
    """One incident as the repository reads it, before presentation fields are added."""

    id: uuid.UUID
    status: IncidentStatus
    damage_type: DamageType | None
    priority: int | None
    priority_reasons: tuple[PriorityReason, ...]
    summary: str | None
    centroid: LatLon | None
    radius_m: float | None
    report_count: int
    people_in_danger: bool
    location_source: LocationSource
    version: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class IncidentListItem:
    row: IncidentRow
    priority_band: PriorityBand | None
    priority_capped: bool


@dataclass(frozen=True, slots=True)
class IncidentListPage:
    """One page of rows. The total comes from `counts`, so the summary and paging agree."""

    rows: list[IncidentRow]


@dataclass(frozen=True, slots=True)
class IncidentCounts:
    """The summary line for one filter, ignoring paging.

    `high + medium + low + not_ranked == total`. `not_ranked_hidden` counts the unranked
    incidents that `min_priority` removed (they'd match with `include_unranked`).
    """

    total: int
    high: int
    medium: int
    low: int
    not_ranked: int
    not_ranked_hidden: int
    may_be_emergency: int


@dataclass(frozen=True, slots=True)
class IncidentListResult:
    items: list[IncidentListItem]
    counts: IncidentCounts
    total: int
    offset: int
    limit: int
    has_more: bool


@dataclass(frozen=True, slots=True)
class IncidentMapRow:
    id: uuid.UUID
    lat: float
    lon: float
    radius_m: float | None
    priority: int | None
    damage_type: DamageType | None
    report_count: int


@dataclass(frozen=True, slots=True)
class IncidentMapRows:
    rows: list[IncidentMapRow]
    truncated: bool


@dataclass(frozen=True, slots=True)
class IncidentMapPoint:
    row: IncidentMapRow
    priority_band: PriorityBand | None


@dataclass(frozen=True, slots=True)
class IncidentMapResult:
    items: list[IncidentMapPoint] = field(default_factory=list)
    truncated: bool = False
