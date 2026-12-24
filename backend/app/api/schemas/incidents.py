"""Request and response bodies for `/incidents/list` and `/incidents/map`.

Requests forbid unknown keys, so a misspelled filter or a second sort key is a 422
rather than being silently ignored.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.enums import DamageType, IncidentStatus, LocationSource
from app.domain.incidents import (
    PRIORITY_MAX,
    PRIORITY_MIN,
    IncidentCounts,
    IncidentFilter,
    IncidentListItem,
    IncidentListResult,
    IncidentMapPoint,
    IncidentMapResult,
    IncidentSort,
    PriorityBand,
    PriorityReason,
    SortDirection,
    SortField,
)

LIST_LIMIT_DEFAULT = 50
LIST_LIMIT_MAX = 200


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IncidentFilterBody(_Request):
    damage_types: list[DamageType | Literal["unclassified"]] = Field(default_factory=list)
    statuses: Annotated[list[IncidentStatus], Field(min_length=1)] = Field(
        default_factory=lambda: [IncidentStatus.OPEN]
    )
    min_priority: int | None = Field(default=None, ge=PRIORITY_MIN, le=PRIORITY_MAX)
    include_unranked: bool = False

    def to_domain(self) -> IncidentFilter:
        return IncidentFilter(
            damage_types=tuple(dict.fromkeys(self.damage_types)),
            statuses=tuple(dict.fromkeys(self.statuses)),
            min_priority=self.min_priority,
            include_unranked=self.include_unranked,
        )


class IncidentSortBody(_Request):
    """Exactly one key, for example `{"priority": "desc"}`."""

    priority: SortDirection | None = None
    updated_at: SortDirection | None = None
    created_at: SortDirection | None = None

    @model_validator(mode="after")
    def _exactly_one_key(self) -> Self:
        chosen = [name for name in SortField if getattr(self, name.value) is not None]
        if len(chosen) != 1:
            raise ValueError("sort needs exactly one of priority, updated_at or created_at")
        return self

    def to_domain(self) -> IncidentSort:
        for name in SortField:
            direction = getattr(self, name.value)
            if direction is not None:
                return IncidentSort(field=name, direction=direction)
        raise AssertionError("validated to have exactly one key")


class IncidentListRequest(_Request):
    filter: IncidentFilterBody = Field(default_factory=IncidentFilterBody)
    sort: IncidentSortBody | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=LIST_LIMIT_DEFAULT, ge=1, le=LIST_LIMIT_MAX)

    def domain_sort(self) -> IncidentSort:
        return self.sort.to_domain() if self.sort is not None else IncidentSort()


class IncidentMapRequest(_Request):
    filter: IncidentFilterBody = Field(default_factory=IncidentFilterBody)


class CentroidResponse(BaseModel):
    lat: float
    lon: float


class PriorityReasonResponse(BaseModel):
    code: str
    label: str
    points: int

    @classmethod
    def from_reason(cls, reason: PriorityReason) -> Self:
        return cls(code=reason.code, label=reason.label, points=reason.points)


class IncidentListItemResponse(BaseModel):
    id: uuid.UUID
    status: IncidentStatus
    damage_type: DamageType | None
    priority: int | None
    priority_band: PriorityBand | None
    priority_reasons: list[PriorityReasonResponse]
    priority_capped: bool
    summary: str | None
    centroid: CentroidResponse | None
    radius_m: float | None
    report_count: int
    people_in_danger: bool
    location_source: LocationSource
    version: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_item(cls, item: IncidentListItem) -> Self:
        row = item.row
        centroid = row.centroid
        return cls(
            id=row.id,
            status=row.status,
            damage_type=row.damage_type,
            priority=row.priority,
            priority_band=item.priority_band,
            priority_reasons=[PriorityReasonResponse.from_reason(r) for r in row.priority_reasons],
            priority_capped=item.priority_capped,
            summary=row.summary,
            centroid=CentroidResponse(lat=centroid.lat, lon=centroid.lon) if centroid else None,
            radius_m=row.radius_m,
            report_count=row.report_count,
            people_in_danger=row.people_in_danger,
            location_source=row.location_source,
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


class IncidentCountsResponse(BaseModel):
    total: int
    high: int
    medium: int
    low: int
    not_ranked: int
    not_ranked_hidden: int
    may_be_emergency: int

    @classmethod
    def from_counts(cls, counts: IncidentCounts) -> Self:
        return cls(
            total=counts.total,
            high=counts.high,
            medium=counts.medium,
            low=counts.low,
            not_ranked=counts.not_ranked,
            not_ranked_hidden=counts.not_ranked_hidden,
            may_be_emergency=counts.may_be_emergency,
        )


class IncidentListResponse(BaseModel):
    items: list[IncidentListItemResponse]
    counts: IncidentCountsResponse
    total: int
    offset: int
    limit: int
    has_more: bool

    @classmethod
    def from_result(cls, result: IncidentListResult) -> Self:
        return cls(
            items=[IncidentListItemResponse.from_item(item) for item in result.items],
            counts=IncidentCountsResponse.from_counts(result.counts),
            total=result.total,
            offset=result.offset,
            limit=result.limit,
            has_more=result.has_more,
        )


class IncidentMapItemResponse(BaseModel):
    id: uuid.UUID
    lat: float
    lon: float
    radius_m: float | None
    priority: int | None
    priority_band: PriorityBand | None
    damage_type: DamageType | None
    report_count: int

    @classmethod
    def from_point(cls, point: IncidentMapPoint) -> Self:
        row = point.row
        return cls(
            id=row.id,
            lat=row.lat,
            lon=row.lon,
            radius_m=row.radius_m,
            priority=row.priority,
            priority_band=point.priority_band,
            damage_type=row.damage_type,
            report_count=row.report_count,
        )


class IncidentMapResponse(BaseModel):
    items: list[IncidentMapItemResponse]
    truncated: bool

    @classmethod
    def from_result(cls, result: IncidentMapResult) -> Self:
        return cls(
            items=[IncidentMapItemResponse.from_point(point) for point in result.items],
            truncated=result.truncated,
        )
