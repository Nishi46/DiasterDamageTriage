"""`WorkOrderRepository` reads, inserts and locks (Feature 8, task 11)."""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.domain.enums import (
    DamageType,
    DescriptionSource,
    IncidentStatus,
    LlmCallOutcome,
    LocationSource,
    WaterDepth,
    WorkOrderStatus,
)
from app.domain.incidents import LatLon
from app.domain.work_orders import DescriptionResult, LlmCall, StructuredFields
from app.extraction.schema import Hazards
from app.models.work_orders import WorkOrder, WorkOrderLlmCall
from app.repositories.work_order_repository import WorkOrderRepository
from tests.factories import ReportSpec, make_work_order, seed_incident

HAZARDS = Hazards(
    road_blocked=True,
    live_wire=False,
    structure_hit=False,
    vehicle_involved=False,
    water_depth=WaterDepth.SHALLOW,
)


def structured(**overrides: Any) -> StructuredFields:
    fields: dict[str, Any] = {
        "title": "Fallen tree — Main St (1 report)",
        "location_note": "Main St",
        "crew_type": "tree_crew",
        "equipment": ("chainsaw", "cones"),
        "safety_notes": ("Check for wires.",),
        "damage_type": DamageType.FALLEN_TREE,
        "priority": 40,
        "priority_reasons": ({"code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 25},),
        "hazards": HAZARDS,
        "location": LatLon(lat=37.6624123, lon=-121.8747456),
        "radius_m": 25.0,
        "report_count": 1,
        "summaries": ("Large oak.",),
    }
    fields.update(overrides)
    return StructuredFields(**fields)


TEMPLATE = DescriptionResult(text="Fallen tree reported.", source=DescriptionSource.TEMPLATE)


def _insert(
    repo: WorkOrderRepository, incident_id: uuid.UUID, **overrides: Any
) -> uuid.UUID | None:
    return repo.insert_draft(
        incident_id=incident_id,
        incident_version=overrides.get("incident_version", 1),
        fields=overrides.get("fields", structured()),
        description=overrides.get("description", TEMPLATE),
    )


def test_insert_draft_copies_every_field(session: Session) -> None:
    incident_id = uuid.uuid4()
    repo = WorkOrderRepository(session)
    llm = DescriptionResult(
        text="Written.", source=DescriptionSource.LLM, model="gemini", prompt_version="wo-v1"
    )

    order_id = _insert(repo, incident_id, incident_version=4, description=llm)
    assert order_id is not None
    record = repo.by_id(order_id)

    assert record is not None
    assert record.incident_id == incident_id
    assert record.incident_version == 4
    assert record.incident_report_count == 1
    assert record.status is WorkOrderStatus.DRAFT
    assert record.version == 0
    assert record.description == "Written."
    assert record.description_source is DescriptionSource.LLM
    assert record.description_model == "gemini"
    assert record.prompt_version == "wo-v1"
    assert record.damage_type is DamageType.FALLEN_TREE
    assert record.priority_reasons == (
        {"code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 25},
    )
    assert record.hazards == HAZARDS
    assert record.location is not None
    assert record.location.lat == pytest.approx(37.6624123, abs=1e-6)
    assert record.location.lon == pytest.approx(-121.8747456, abs=1e-6)
    assert record.equipment == ("chainsaw", "cones")
    assert record.safety_notes == ("Check for wires.",)
    assert record.edited_fields == ()
    assert record.dispatcher_notes is None
    assert record.drafted_at is not None


def test_a_draft_without_a_location(session: Session) -> None:
    repo = WorkOrderRepository(session)
    order_id = _insert(repo, uuid.uuid4(), fields=structured(location=None, radius_m=None))
    assert order_id is not None
    record = repo.by_id(order_id)
    assert record is not None
    assert record.location is None
    assert record.radius_m is None


def test_second_insert_draft_returns_none(session: Session) -> None:
    """Edge 8: the unique partial index, without an exception."""
    incident_id = uuid.uuid4()
    repo = WorkOrderRepository(session)

    first = _insert(repo, incident_id)
    second = _insert(repo, incident_id)

    assert first is not None
    assert second is None
    count = session.scalar(
        select(func.count()).select_from(WorkOrder).where(WorkOrder.incident_id == incident_id)
    )
    assert count == 1


def test_after_a_reject_a_new_draft_inserts(session: Session) -> None:
    incident_id = uuid.uuid4()
    session.add(make_work_order(incident_id, status=WorkOrderStatus.REJECTED))
    session.flush()

    assert _insert(WorkOrderRepository(session), incident_id) is not None


def test_soft_deleted_orders_are_invisible(session: Session) -> None:
    incident_id = uuid.uuid4()
    gone = make_work_order(incident_id, deleted_at=datetime.now(UTC))
    gone_approved = make_work_order(
        incident_id, status=WorkOrderStatus.APPROVED, deleted_at=datetime.now(UTC)
    )
    session.add_all([gone, gone_approved])
    session.flush()
    repo = WorkOrderRepository(session)

    assert repo.by_id(gone.id) is None
    assert repo.active_draft_for(incident_id) is None
    assert repo.latest_decided_for(incident_id) is None
    assert repo.approved_at_version(incident_id, 1) is False
    assert repo.slot_for(incident_id) is None
    assert repo.lock(gone.id) is None
    # And the index ignores it, so a new draft inserts.
    assert _insert(repo, incident_id) is not None


def test_active_draft_and_latest_decided(session: Session) -> None:
    incident_id = uuid.uuid4()
    older = make_work_order(
        incident_id, status=WorkOrderStatus.REJECTED, created_at=datetime(2026, 1, 1, tzinfo=UTC)
    )
    newer = make_work_order(incident_id, status=WorkOrderStatus.APPROVED, incident_version=3)
    draft = make_work_order(incident_id)
    session.add_all([older, newer, draft])
    session.flush()
    repo = WorkOrderRepository(session)

    active = repo.active_draft_for(incident_id)
    latest = repo.latest_decided_for(incident_id)

    assert active is not None and active.id == draft.id
    assert latest is not None and latest.id == newer.id
    assert repo.approved_at_version(incident_id, 3) is True
    assert repo.approved_at_version(incident_id, 4) is False


def test_lock_takes_for_update(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as setup:
        order = make_work_order(uuid.uuid4())
        setup.add(order)
        setup.commit()
        order_id = order.id

    with session_factory() as holder, session_factory() as other:
        locked = WorkOrderRepository(holder).lock(order_id)
        assert locked is not None and locked.id == order_id
        with pytest.raises(OperationalError, match="could not obtain lock"):
            other.execute(
                text("SELECT id FROM work_orders WHERE id = :id FOR UPDATE NOWAIT"),
                {"id": order_id},
            )
        other.rollback()
        holder.rollback()


def test_record_llm_call_stores_only_the_code(session: Session) -> None:
    incident_id = uuid.uuid4()
    repo = WorkOrderRepository(session)
    call = LlmCall(
        model="gemini",
        prompt_version="wo-v1",
        outcome=LlmCallOutcome.INVALID_OUTPUT,
        error="INVALID_OUTPUT:markdown",
    )

    call_id = repo.record_llm_call(incident_id=incident_id, work_order_id=None, call=call)
    row = session.get(WorkOrderLlmCall, call_id)

    assert row is not None
    assert row.incident_id == incident_id
    assert row.work_order_id is None
    assert row.outcome == "invalid_output"
    assert row.error == "INVALID_OUTPUT:markdown"
    assert row.gemini_calls == 1
    assert row.model == "gemini"


def test_incident_snapshot(session: Session) -> None:
    incident = seed_incident(
        session,
        priority=60,
        reasons=[{"code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 25}],
        version=3,
    )
    repo = WorkOrderRepository(session)

    snapshot = repo.incident_snapshot(incident.id)

    assert snapshot is not None
    assert snapshot.id == incident.id
    assert snapshot.status is IncidentStatus.OPEN
    assert snapshot.version == 3
    assert snapshot.report_count == 1
    assert snapshot.damage_type is DamageType.FALLEN_TREE
    assert snapshot.priority == 60
    assert snapshot.priority_reasons[0]["code"] == "ROAD_BLOCKED"
    assert snapshot.location is not None
    assert snapshot.location.lat == pytest.approx(37.6624, abs=1e-6)
    assert snapshot.location.lon == pytest.approx(-121.8747, abs=1e-6)
    assert snapshot.radius_m == 25.0
    assert snapshot.location_source is LocationSource.GPS
    assert repo.incident_snapshot(uuid.uuid4()) is None


def test_location_source_is_the_most_precise_active_member(session: Session) -> None:
    """The same rule as the incident list and detail."""
    incident = seed_incident(
        session,
        reports=(
            ReportSpec(source=LocationSource.EXIF, accuracy_m=50.0),
            ReportSpec(source=LocationSource.GPS, accuracy_m=3.0, active=False),
            ReportSpec(source=LocationSource.MANUAL, accuracy_m=20.0),
        ),
    )

    snapshot = WorkOrderRepository(session).incident_snapshot(incident.id)

    assert snapshot is not None
    assert snapshot.location_source is LocationSource.MANUAL


def test_no_centroid_means_no_location_source(session: Session) -> None:
    incident = seed_incident(session, centroid=None, radius_m=None)

    snapshot = WorkOrderRepository(session).incident_snapshot(incident.id)

    assert snapshot is not None
    assert snapshot.location_source is LocationSource.NONE


def test_a_soft_deleted_incident_has_no_snapshot(session: Session) -> None:
    incident = seed_incident(session, deleted_at=datetime.now(UTC))

    assert WorkOrderRepository(session).incident_snapshot(incident.id) is None
