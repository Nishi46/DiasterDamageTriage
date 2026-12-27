import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from app.api.schemas.work_orders import (
    RejectRequest,
    UpdateRequest,
    WorkOrderResponse,
    WorkOrderViewResponse,
)
from app.domain.enums import IncidentStatus, LocationSource, WaterDepth
from app.domain.incidents import LatLon
from app.domain.work_orders import (
    CrewOption,
    IncidentNow,
    IncidentSnapshot,
    Staleness,
    StaleReason,
    WorkOrderView,
)
from app.extraction.schema import Hazards
from tests.work_orders.test_stale import _record

ID = str(uuid.uuid4())


def _update(**fields: Any) -> UpdateRequest:
    return UpdateRequest.model_validate({"id": ID, "version": 0, **fields})


@pytest.mark.parametrize(
    "fields",
    [
        {"unknown": 1},
        {"title": "x" * 121},
        {"title": ""},
        {"title": None},
        {"description": "x" * 2001},
        {"description": None},
        {"crew_type": None},
        {"location_note": "x" * 301},
        {"dispatcher_notes": "x" * 1001},
        {"equipment": [f"item {i}" for i in range(21)]},
        {"equipment": ["x" * 121]},
        {"safety_notes": [""]},
        {"version": -1},
    ],
    ids=lambda f: next(iter(f)),
)
def test_bad_updates_fail_validation(fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _update(**fields)


def test_edits_hold_only_the_sent_fields() -> None:
    request = _update(title="  Tree on Maple ", location_note="  ", equipment=[" saw "])

    assert request.edits() == {
        "title": "Tree on Maple",
        "location_note": None,
        "equipment": ["saw"],
    }


def test_a_null_optional_field_clears_it() -> None:
    assert _update(dispatcher_notes=None).edits() == {"dispatcher_notes": None}


@pytest.mark.parametrize("reason", ["", "   ", "x" * 501])
def test_bad_reject_reasons_fail(reason: str) -> None:
    with pytest.raises(ValidationError):
        RejectRequest.model_validate({"id": ID, "version": 0, "reason": reason})


def test_a_missing_reason_fails() -> None:
    with pytest.raises(ValidationError):
        RejectRequest.model_validate({"id": ID, "version": 0})


def _view(stale: Staleness, **record: Any) -> WorkOrderView:
    rec = _record(**record)
    snapshot = IncidentSnapshot(
        id=rec.incident_id,
        status=IncidentStatus.OPEN,
        version=4,
        merged_into_id=None,
        report_count=3,
        damage_type=None,
        priority=70,
        priority_reasons=(),
        location=LatLon(lat=37.6, lon=-121.8),
        radius_m=10.0,
        location_source=LocationSource.GPS,
    )
    hazards = Hazards(
        road_blocked=False,
        live_wire=True,
        structure_hit=False,
        vehicle_involved=False,
        water_depth=WaterDepth.NONE,
    )
    return WorkOrderView(
        record=rec,
        staleness=stale,
        incident=IncidentNow(snapshot=snapshot, hazards=hazards, people_in_danger=True),
        crew_options=(CrewOption(value="tree_crew", label="Tree crew"),),
    )


def test_from_view_maps_every_field() -> None:
    local = timezone(timedelta(hours=-8))
    view = _view(
        Staleness(reason=StaleReason.INCIDENT_CHANGED),
        drafted_at=datetime(2026, 12, 22, 6, 12, tzinfo=local),
    )

    body = WorkOrderViewResponse.from_view(view).model_dump(mode="json")
    order = body["work_order"]

    assert order["is_stale"] is True
    assert order["stale_reason"] == "INCIDENT_CHANGED"
    assert order["merged_into_id"] is None
    assert order["drafted_at"] == "2026-12-22T14:12:00Z"
    assert order["location"] == {"lat": 37.66, "lon": -121.87}
    assert order["hazards"]["water_depth"] == "none"
    assert order["incident_report_count"] == 2
    assert order["equipment"] == ["chainsaw"]
    assert body["incident"]["report_count"] == 3
    assert body["incident"]["people_in_danger"] is True
    assert body["incident"]["hazards"]["live_wire"] is True
    assert body["incident"]["location"] == {"lat": 37.6, "lon": -121.8}
    assert body["incident"]["location_source"] == "gps"
    assert body["crew_options"] == [{"value": "tree_crew", "label": "Tree crew"}]
    assert set(order) == set(WorkOrderResponse.model_fields)


def test_merged_into_id_only_for_merged() -> None:
    survivor = uuid.uuid4()
    merged = WorkOrderViewResponse.from_view(
        _view(Staleness(reason=StaleReason.INCIDENT_MERGED, merged_into_id=survivor))
    )

    assert merged.work_order.merged_into_id == survivor
