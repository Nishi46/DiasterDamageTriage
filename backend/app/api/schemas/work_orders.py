"""Request and response bodies for the work order endpoints (Feature 8).

Requests forbid unknown keys and enforce the spec's limits; `actor_name` never comes from a
body. Every endpoint answers with the read shape `{work_order, incident, crew_options}`, so
the client can put any response straight into its cache; `draft` adds `created` and
`refresh` adds `changes`.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Self

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from app.api.schemas.incidents import CentroidResponse, PriorityReasonResponse
from app.domain.enums import (
    DamageType,
    DescriptionSource,
    IncidentStatus,
    LocationSource,
    WaterDepth,
    WorkOrderStatus,
)
from app.domain.incidents import LatLon
from app.domain.work_orders import (
    DESCRIPTION_MAX_LENGTH,
    DISPATCHER_NOTES_MAX_LENGTH,
    EDITABLE_FIELDS,
    LIST_ITEM_MAX_LENGTH,
    LIST_MAX_ITEMS,
    LOCATION_NOTE_MAX_LENGTH,
    REJECTION_REASON_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    DraftOutcome,
    IncidentNow,
    RefreshOutcome,
    StaleReason,
    WorkOrderRecord,
    WorkOrderView,
)
from app.extraction.schema import Hazards

# Fields that can't be cleared: the columns are NOT NULL.
_REQUIRED_WHEN_SENT = frozenset({"title", "description", "crew_type", "equipment", "safety_notes"})


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(_utc)]


def _strip(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


def _strip_or_none(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip() or None
    return value


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


Version = Annotated[int, Field(ge=0)]
Item = Annotated[str, BeforeValidator(_strip), Field(min_length=1, max_length=LIST_ITEM_MAX_LENGTH)]
Items = Annotated[list[Item], Field(max_length=LIST_MAX_ITEMS)]
Title = Annotated[str, BeforeValidator(_strip), Field(min_length=1, max_length=TITLE_MAX_LENGTH)]
Description = Annotated[
    str, BeforeValidator(_strip), Field(min_length=1, max_length=DESCRIPTION_MAX_LENGTH)
]
CrewType = Annotated[str, BeforeValidator(_strip), Field(min_length=1)]
LocationNote = Annotated[str, Field(max_length=LOCATION_NOTE_MAX_LENGTH)]
DispatcherNotes = Annotated[str, Field(max_length=DISPATCHER_NOTES_MAX_LENGTH)]


class DraftRequest(_Request):
    incident_id: uuid.UUID


class VersionedRequest(_Request):
    id: uuid.UUID
    version: Version


class UpdateRequest(VersionedRequest):
    """Absent fields aren't changed. `location_note` and `dispatcher_notes` can be cleared
    with null or blank text; the other fields can't be null."""

    title: Title | None = None
    description: Description | None = None
    location_note: Annotated[LocationNote | None, BeforeValidator(_strip_or_none)] = None
    crew_type: CrewType | None = None
    equipment: Items | None = None
    safety_notes: Items | None = None
    dispatcher_notes: Annotated[DispatcherNotes | None, BeforeValidator(_strip_or_none)] = None

    @field_validator(*sorted(_REQUIRED_WHEN_SENT), mode="after")
    @classmethod
    def _not_null(cls, value: Any) -> Any:
        # Runs only for fields that were sent: a sent null on a NOT NULL column is an error.
        if value is None:
            raise ValueError("can't be empty")
        return value

    def edits(self) -> dict[str, Any]:
        return {
            name: getattr(self, name) for name in EDITABLE_FIELDS if name in self.model_fields_set
        }


class RejectRequest(VersionedRequest):
    reason: Annotated[
        str, BeforeValidator(_strip), Field(min_length=1, max_length=REJECTION_REASON_MAX_LENGTH)
    ]


# Responses


def _location(point: LatLon | None) -> CentroidResponse | None:
    return None if point is None else CentroidResponse(lat=point.lat, lon=point.lon)


class HazardsResponse(BaseModel):
    road_blocked: bool
    live_wire: bool
    structure_hit: bool
    vehicle_involved: bool
    water_depth: WaterDepth

    @classmethod
    def from_hazards(cls, hazards: Hazards) -> Self:
        return cls.model_validate(hazards.model_dump())


def _reason(raw: dict[str, Any]) -> PriorityReasonResponse:
    return PriorityReasonResponse(
        code=str(raw.get("code", "")),
        label=str(raw.get("label", "")),
        points=int(raw.get("points", 0)),
    )


class WorkOrderResponse(BaseModel):
    id: uuid.UUID
    incident_id: uuid.UUID
    incident_version: int
    incident_report_count: int
    status: WorkOrderStatus
    version: int
    title: str
    description: str
    description_source: DescriptionSource
    description_model: str | None
    prompt_version: str | None
    damage_type: DamageType | None
    priority: int | None
    priority_reasons: list[PriorityReasonResponse]
    hazards: HazardsResponse
    location: CentroidResponse | None
    radius_m: float | None
    location_note: str | None
    crew_type: str
    equipment: list[str]
    safety_notes: list[str]
    dispatcher_notes: str | None
    edited_fields: list[str]
    decided_by: str | None
    decided_at: UtcDatetime | None
    rejection_reason: str | None
    is_stale: bool
    stale_reason: StaleReason | None
    merged_into_id: uuid.UUID | None
    drafted_at: UtcDatetime
    created_at: UtcDatetime
    updated_at: UtcDatetime

    @classmethod
    def from_view(cls, view: WorkOrderView) -> Self:
        r: WorkOrderRecord = view.record
        stale = view.staleness
        return cls(
            id=r.id,
            incident_id=r.incident_id,
            incident_version=r.incident_version,
            incident_report_count=r.incident_report_count,
            status=r.status,
            version=r.version,
            title=r.title,
            description=r.description,
            description_source=r.description_source,
            description_model=r.description_model,
            prompt_version=r.prompt_version,
            damage_type=r.damage_type,
            priority=r.priority,
            priority_reasons=[_reason(reason) for reason in r.priority_reasons],
            hazards=HazardsResponse.from_hazards(r.hazards),
            location=_location(r.location),
            radius_m=r.radius_m,
            location_note=r.location_note,
            crew_type=r.crew_type,
            equipment=list(r.equipment),
            safety_notes=list(r.safety_notes),
            dispatcher_notes=r.dispatcher_notes,
            edited_fields=list(r.edited_fields),
            decided_by=r.decided_by,
            decided_at=r.decided_at,
            rejection_reason=r.rejection_reason,
            is_stale=stale.is_stale,
            stale_reason=stale.reason,
            merged_into_id=stale.merged_into_id
            if stale.reason is StaleReason.INCIDENT_MERGED
            else None,
            drafted_at=r.drafted_at,
            created_at=r.created_at,
            updated_at=r.updated_at,
        )


class IncidentNowResponse(BaseModel):
    """The incident as it is now; the stale banner compares it with the drafted copy."""

    id: uuid.UUID
    status: IncidentStatus
    version: int
    merged_into_id: uuid.UUID | None
    report_count: int
    priority: int | None
    hazards: HazardsResponse
    location: CentroidResponse | None
    location_source: LocationSource
    people_in_danger: bool

    @classmethod
    def from_incident(cls, incident: IncidentNow) -> Self:
        s = incident.snapshot
        return cls(
            id=s.id,
            status=s.status,
            version=s.version,
            merged_into_id=s.merged_into_id,
            report_count=s.report_count,
            priority=s.priority,
            hazards=HazardsResponse.from_hazards(incident.hazards),
            location=_location(s.location),
            location_source=s.location_source,
            people_in_danger=incident.people_in_danger,
        )


class CrewOptionResponse(BaseModel):
    value: str
    label: str


class WorkOrderViewResponse(BaseModel):
    work_order: WorkOrderResponse
    incident: IncidentNowResponse | None  # null when the incident is gone
    crew_options: list[CrewOptionResponse]

    @classmethod
    def from_view(cls, view: WorkOrderView) -> Self:
        return cls(
            work_order=WorkOrderResponse.from_view(view),
            incident=None
            if view.incident is None
            else IncidentNowResponse.from_incident(view.incident),
            crew_options=[
                CrewOptionResponse(value=o.value, label=o.label) for o in view.crew_options
            ],
        )


class DraftResponse(WorkOrderViewResponse):
    created: bool

    @classmethod
    def from_outcome(cls, outcome: DraftOutcome) -> Self:
        base = WorkOrderViewResponse.from_view(outcome.view)
        return cls(**dict(base), created=outcome.created)


class RefreshChangesResponse(BaseModel):
    updated: list[str]
    kept: list[str]


class RefreshResponse(WorkOrderViewResponse):
    changes: RefreshChangesResponse

    @classmethod
    def from_outcome(cls, outcome: RefreshOutcome) -> Self:
        base = WorkOrderViewResponse.from_view(outcome.view)
        return cls(
            **dict(base),
            changes=RefreshChangesResponse(
                updated=list(outcome.changes.updated), kept=list(outcome.changes.kept)
            ),
        )
