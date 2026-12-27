"""Work orders (Feature 8): pure types, field limits and the field lists the manager and
the API share. No database access (`tests/test_layer_imports.py`)."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Final

from app.domain.enums import (
    DamageType,
    DescriptionSource,
    IncidentStatus,
    LlmCallOutcome,
    LocationSource,
    WorkOrderStatus,
)
from app.domain.incidents import LatLon
from app.extraction.schema import Hazards

# Field limits (spec, "POST /api/v1/work-order/update"). The API validates them; the
# builder clips what it writes to fit.
TITLE_MAX_LENGTH: Final = 120
DESCRIPTION_MAX_LENGTH: Final = 2000
LOCATION_NOTE_MAX_LENGTH: Final = 300
LIST_MAX_ITEMS: Final = 20
LIST_ITEM_MAX_LENGTH: Final = 120
DISPATCHER_NOTES_MAX_LENGTH: Final = 1000
REJECTION_REASON_MAX_LENGTH: Final = 500
# A model-written description longer than this fails the check and the template is used.
LLM_DESCRIPTION_MAX_LENGTH: Final = 800
# The most extraction summaries the model is sent (the oldest first), so a large incident
# keeps the request small. Part of the request, not the pinned prompt file.
LLM_MAX_SUMMARIES: Final = 10

# What `POST /work-order/update` may change, in the order `edited_fields` reports them.
EDITABLE_FIELDS: Final[tuple[str, ...]] = (
    "title",
    "description",
    "location_note",
    "crew_type",
    "equipment",
    "safety_notes",
    "dispatcher_notes",
)
# What a refresh rebuilds, unless the dispatcher edited it. `dispatcher_notes` and
# `edited_fields` are never rebuilt.
REBUILDABLE_FIELDS: Final[tuple[str, ...]] = (
    "title",
    "description",
    "location_note",
    "crew_type",
    "equipment",
    "safety_notes",
    "damage_type",
    "priority",
    "priority_reasons",
    "hazards",
    "location",
    "radius_m",
)


class StaleReason(StrEnum):
    INCIDENT_CHANGED = "INCIDENT_CHANGED"
    INCIDENT_MERGED = "INCIDENT_MERGED"
    INCIDENT_CLOSED = "INCIDENT_CLOSED"


@dataclass(frozen=True, slots=True)
class Staleness:
    reason: StaleReason | None = None
    merged_into_id: uuid.UUID | None = None  # set only for INCIDENT_MERGED

    @property
    def is_stale(self) -> bool:
        return self.reason is not None


NOT_STALE: Final = Staleness()


@dataclass(frozen=True, slots=True)
class IncidentSnapshot:
    """An incident's row as a work order copies it. Locations are the cached centroid (R4)."""

    id: uuid.UUID
    status: IncidentStatus
    version: int
    merged_into_id: uuid.UUID | None
    report_count: int
    damage_type: DamageType | None
    priority: int | None
    priority_reasons: tuple[dict[str, Any], ...]
    location: LatLon | None
    radius_m: float | None
    # The most precise active member's source, as the incident list and detail show it.
    location_source: LocationSource


@dataclass(frozen=True, slots=True)
class IncidentNow:
    """The incident's current summary in a work order response; the stale banner compares
    it with the order's drafted copy."""

    snapshot: IncidentSnapshot
    hazards: Hazards
    people_in_danger: bool


@dataclass(frozen=True, slots=True)
class CrewOption:
    value: str
    label: str


@dataclass(frozen=True, slots=True)
class CrewPlan:
    crew_type: str
    equipment: tuple[str, ...]
    safety_notes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class StructuredFields:
    """Everything a draft fills by rule. `summaries` go only to the model, never stored."""

    title: str
    location_note: str | None
    crew_type: str
    equipment: tuple[str, ...]
    safety_notes: tuple[str, ...]
    damage_type: DamageType | None
    priority: int | None
    priority_reasons: tuple[dict[str, Any], ...]
    hazards: Hazards
    location: LatLon | None
    radius_m: float | None
    report_count: int
    summaries: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LlmCall:
    """One model call, as `work_order_llm_calls` records it. `error` is a code, never text."""

    model: str
    prompt_version: str
    outcome: LlmCallOutcome
    error: str | None = None


@dataclass(frozen=True, slots=True)
class DescriptionResult:
    text: str
    source: DescriptionSource
    model: str | None = None  # set only when source is llm
    prompt_version: str | None = None  # set only when source is llm
    call: LlmCall | None = None  # set whenever a model was called, even if it failed


@dataclass(frozen=True, slots=True)
class WorkOrderRecord:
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
    priority_reasons: tuple[dict[str, Any], ...]
    hazards: Hazards
    location: LatLon | None
    radius_m: float | None
    location_note: str | None
    crew_type: str
    equipment: tuple[str, ...]
    safety_notes: tuple[str, ...]
    dispatcher_notes: str | None
    edited_fields: tuple[str, ...]
    decided_by: str | None
    decided_at: datetime | None
    rejection_reason: str | None
    drafted_at: datetime
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class WorkOrderView:
    """What every work order endpoint returns: the order, whether it's stale, the incident
    now (None when it's gone) and the crew choices from the rules file."""

    record: WorkOrderRecord
    staleness: Staleness
    incident: IncidentNow | None
    crew_options: tuple[CrewOption, ...]


@dataclass(frozen=True, slots=True)
class DraftOutcome:
    view: WorkOrderView
    created: bool


@dataclass(frozen=True, slots=True)
class RefreshChanges:
    updated: tuple[str, ...]
    kept: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RefreshOutcome:
    view: WorkOrderView
    changes: RefreshChanges


# Values an update may set. Absent keys aren't sent; `None` clears an optional text field.
WorkOrderEdits = dict[str, Any]
