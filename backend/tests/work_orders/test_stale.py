import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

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
    IncidentSnapshot,
    StaleReason,
    StructuredFields,
    WorkOrderRecord,
)
from app.extraction.schema import Hazards
from app.work_orders.stale import can_draft, refresh_changes, staleness

NO_HAZARDS = Hazards(
    road_blocked=False,
    live_wire=False,
    structure_hit=False,
    vehicle_involved=False,
    water_depth=WaterDepth.NONE,
)


def _record(**overrides: Any) -> WorkOrderRecord:
    now = datetime.now(UTC)
    fields: dict[str, Any] = {
        "id": uuid.uuid4(),
        "incident_id": uuid.uuid4(),
        "incident_version": 3,
        "incident_report_count": 2,
        "status": WorkOrderStatus.DRAFT,
        "version": 0,
        "title": "Fallen tree — Main St (2 reports)",
        "description": "Old text.",
        "description_source": DescriptionSource.TEMPLATE,
        "description_model": None,
        "prompt_version": None,
        "damage_type": DamageType.FALLEN_TREE,
        "priority": 40,
        "priority_reasons": (),
        "hazards": NO_HAZARDS,
        "location": LatLon(lat=37.66, lon=-121.87),
        "radius_m": 25.0,
        "location_note": "Main St",
        "crew_type": "tree_crew",
        "equipment": ("chainsaw",),
        "safety_notes": (),
        "dispatcher_notes": None,
        "edited_fields": (),
        "decided_by": None,
        "decided_at": None,
        "rejection_reason": None,
        "drafted_at": now,
        "created_at": now,
        "updated_at": now,
    }
    fields.update(overrides)
    return WorkOrderRecord(**fields)


def _incident(record: WorkOrderRecord, **overrides: Any) -> IncidentSnapshot:
    fields: dict[str, Any] = {
        "id": record.incident_id,
        "status": IncidentStatus.OPEN,
        "version": record.incident_version,
        "merged_into_id": None,
        "report_count": 2,
        "damage_type": DamageType.FALLEN_TREE,
        "priority": 40,
        "priority_reasons": (),
        "location": None,
        "radius_m": None,
        "location_source": LocationSource.NONE,
    }
    fields.update(overrides)
    return IncidentSnapshot(**fields)


def test_same_version_and_open_is_not_stale() -> None:
    record = _record()
    assert staleness(record, _incident(record)).reason is None


def test_a_newer_version_is_changed() -> None:
    record = _record()
    result = staleness(record, _incident(record, version=4))
    assert result.reason is StaleReason.INCIDENT_CHANGED
    assert result.is_stale


def test_merged_carries_the_survivor() -> None:
    record = _record()
    survivor = uuid.uuid4()
    result = staleness(
        record,
        _incident(record, status=IncidentStatus.MERGED, merged_into_id=survivor, version=4),
    )
    assert result.reason is StaleReason.INCIDENT_MERGED
    assert result.merged_into_id == survivor


def test_closed_and_missing_are_closed() -> None:
    record = _record()
    closed = staleness(record, _incident(record, status=IncidentStatus.CLOSED))
    assert closed.reason is StaleReason.INCIDENT_CLOSED
    assert staleness(record, None).reason is StaleReason.INCIDENT_CLOSED


@pytest.mark.parametrize("status", [WorkOrderStatus.APPROVED, WorkOrderStatus.REJECTED])
def test_decided_orders_are_never_stale(status: WorkOrderStatus) -> None:
    record = _record(status=status)
    assert staleness(record, _incident(record, version=9)).reason is None
    assert staleness(record, None).reason is None


def _fields(record: WorkOrderRecord, **overrides: Any) -> StructuredFields:
    fields: dict[str, Any] = {
        "title": record.title,
        "location_note": record.location_note,
        "crew_type": record.crew_type,
        "equipment": record.equipment,
        "safety_notes": record.safety_notes,
        "damage_type": record.damage_type,
        "priority": record.priority,
        "priority_reasons": record.priority_reasons,
        "hazards": record.hazards,
        "location": record.location,
        "radius_m": record.radius_m,
        "report_count": record.incident_report_count,
        "summaries": (),
    }
    fields.update(overrides)
    return StructuredFields(**fields)


def test_refresh_changes_lists_only_fields_that_differ() -> None:
    record = _record()
    rebuilt = _fields(record, title="Fallen tree — Main St (3 reports)", priority=55)

    changes = refresh_changes(record, rebuilt, description=record.description)

    assert changes.updated == ("title", "priority")
    assert changes.kept == ()


def test_a_new_description_is_listed_as_updated() -> None:
    record = _record()

    changes = refresh_changes(record, _fields(record), description="New text.")

    assert changes.updated == ("description",)


def test_refresh_changes_lists_kept() -> None:
    """Edge 13: an edited field that the rebuild would change is kept, not updated."""
    record = _record(edited_fields=("equipment", "title"))
    rebuilt = _fields(record, equipment=("chainsaw", "detour signs"), priority=55)

    changes = refresh_changes(record, rebuilt, description=None)

    assert changes.updated == ("priority",)
    assert changes.kept == ("equipment",)


def test_an_edited_description_is_always_kept() -> None:
    record = _record(edited_fields=("description",))

    changes = refresh_changes(record, _fields(record), description=None)

    assert changes.kept == ("description",)


def test_hazards_and_location_compare_by_value() -> None:
    record = _record()
    rebuilt = _fields(
        record,
        hazards=NO_HAZARDS.model_copy(update={"live_wire": True}),
        location=LatLon(lat=37.67, lon=-121.87),
    )

    changes = refresh_changes(record, rebuilt, description=record.description)

    assert changes.updated == ("hazards", "location")


@pytest.mark.parametrize(
    ("status", "draft", "approved_at_version", "expected"),
    [
        (IncidentStatus.OPEN, False, False, True),
        (IncidentStatus.OPEN, True, False, False),
        (IncidentStatus.OPEN, False, True, False),
        (IncidentStatus.CLOSED, False, False, False),
        (IncidentStatus.MERGED, False, False, False),
    ],
)
def test_can_draft(
    status: IncidentStatus, draft: bool, approved_at_version: bool, expected: bool
) -> None:
    assert (
        can_draft(
            incident_status=status,
            has_active_draft=draft,
            approved_at_current_version=approved_at_version,
        )
        is expected
    )
