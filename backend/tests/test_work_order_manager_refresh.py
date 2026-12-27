"""`WorkOrderManager.refresh` against real merges and splits (Feature 8, task 15)."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import ApiError
from app.config import Settings
from app.domain import error_codes
from app.domain.enums import (
    Actor,
    DescriptionSource,
    ExtractionPauseReason,
    WorkOrderStatus,
)
from app.domain.work_orders import StaleReason
from app.extraction.providers.base import ModelRequest
from app.managers.merge_manager import SpatialMergeManager
from app.managers.priority_manager import DefaultPriorityManager
from app.models.work_orders import WorkOrder
from app.priority.rules import DEFAULT_RULES_PATH, load_rules
from app.repositories.extraction_pause_repository import ExtractionPauseRepository
from app.repositories.work_order_repository import WorkOrderRepository
from tests.extraction.fakes import FakeVisionModel
from tests.factories import make_work_order_llm_call
from tests.merge.helpers import TOWN, metres_east, place_report, unit_vector
from tests.work_order_helpers import (
    ACTOR,
    bump_incident,
    llm_calls,
    make_work_order_manager,
    seed_open,
)

BASE = unit_vector(31)


def _merge() -> SpatialMergeManager:
    settings = Settings(_env_file=None)
    priority = DefaultPriorityManager(load_rules(DEFAULT_RULES_PATH), 0.4)
    return SpatialMergeManager(settings, priority)


def _place(session: Session, merge: SpatialMergeManager, metres: float, **changes: Any) -> Any:
    placed = place_report(session, merge, at=metres_east(TOWN, metres), embedding=BASE, **changes)
    session.commit()
    return placed


def test_join_makes_draft_stale_then_refresh_clears_it(session: Session) -> None:
    """Edge 3."""
    merge = _merge()
    first = _place(session, merge, 0)
    manager = make_work_order_manager(session)
    draft = manager.draft(first.incident_id, actor_name=ACTOR).view.record

    joined = _place(session, merge, 20, hazards={**_hazards(), "live_wire": True})
    assert joined.incident_id == first.incident_id

    assert manager.read(draft.id).staleness.reason is StaleReason.INCIDENT_CHANGED
    outcome = manager.refresh(draft.id, version=0)

    record = outcome.view.record
    assert outcome.view.staleness.is_stale is False
    assert record.incident_report_count == 2
    assert record.version == 1
    assert record.crew_type == "utility_liaison"
    assert "title" in outcome.changes.updated
    assert "priority" in outcome.changes.updated
    assert "hazards" in outcome.changes.updated
    assert outcome.changes.kept == ()


def _hazards() -> dict[str, Any]:
    return {
        "road_blocked": True,
        "live_wire": False,
        "structure_hit": False,
        "vehicle_involved": False,
        "water_depth": "none",
    }


def test_edited_equipment_is_kept(session: Session) -> None:
    """Edge 13."""
    merge = _merge()
    first = _place(session, merge, 0)
    manager = make_work_order_manager(session)
    draft = manager.draft(first.incident_id, actor_name=ACTOR).view.record
    manager.update(draft.id, version=0, edits={"equipment": ["my saw"]})
    _place(session, merge, 20, hazards={**_hazards(), "water_depth": "deep"})

    outcome = manager.refresh(draft.id, version=1)

    assert outcome.view.record.equipment == ("my saw",)
    assert outcome.view.record.edited_fields == ("equipment",)
    assert "equipment" in outcome.changes.kept
    assert "equipment" not in outcome.changes.updated
    assert "Water may hide damaged road surface." in outcome.view.record.safety_notes


def test_an_edited_description_means_no_model_call(session: Session) -> None:
    merge = _merge()
    first = _place(session, merge, 0)
    draft = make_work_order_manager(session).draft(first.incident_id, actor_name=ACTOR).view.record
    model = FakeVisionModel([json.dumps({"description": "Should not be used."})])
    manager = make_work_order_manager(session, model)
    manager.update(draft.id, version=0, edits={"description": "Mine."})
    _place(session, merge, 20)

    outcome = manager.refresh(draft.id, version=1)

    assert model.calls == []
    assert outcome.view.record.description == "Mine."
    assert outcome.changes.kept == ("description",)


def test_refresh_rewrites_the_description_with_the_model(session: Session) -> None:
    merge = _merge()
    first = _place(session, merge, 0)
    draft = make_work_order_manager(session).draft(first.incident_id, actor_name=ACTOR)
    _place(session, merge, 20)
    model = FakeVisionModel([{"description": "Two residents reported a fallen oak."}])

    outcome = make_work_order_manager(session, model).refresh(draft.view.record.id, version=0)

    assert outcome.view.record.description_source is DescriptionSource.LLM
    assert "description" in outcome.changes.updated


def test_split_rebuilds_from_remaining_reports(session: Session) -> None:
    """Edge 5."""
    merge = _merge()
    first = _place(session, merge, 0)
    second = _place(session, merge, 20, hazards={**_hazards(), "live_wire": True})
    manager = make_work_order_manager(session)
    draft = manager.draft(first.incident_id, actor_name=ACTOR).view.record
    assert draft.crew_type == "utility_liaison"

    result = merge.split(
        session,
        incident_id=first.incident_id,
        report_ids=[second.report_id],
        actor=Actor.DISPATCHER,
        actor_name=ACTOR,
    )
    session.commit()

    assert manager.read(draft.id).staleness.reason is StaleReason.INCIDENT_CHANGED
    refreshed = manager.refresh(draft.id, version=0).view.record
    assert refreshed.incident_report_count == 1
    assert refreshed.crew_type == "tree_crew"
    assert refreshed.hazards.live_wire is False
    assert WorkOrderRepository(session).slot_for(result.created_incident_id) is None


def test_absorbed_incident_is_merged_stale_and_refresh_409s(session: Session) -> None:
    """Edge 4: A (two reports) absorbs B (one) through a bridging report."""
    merge = _merge()
    a = _place(session, merge, 0)
    _place(session, merge, -20)
    b = _place(session, merge, 200)
    assert a.incident_id != b.incident_id
    manager = make_work_order_manager(session)
    draft = manager.draft(b.incident_id, actor_name=ACTOR).view.record

    bridge = _place(session, merge, 110)
    assert bridge.incident_id == a.incident_id

    stale = manager.read(draft.id).staleness
    assert stale.reason is StaleReason.INCIDENT_MERGED
    assert stale.merged_into_id == a.incident_id
    with pytest.raises(ApiError) as caught:
        manager.refresh(draft.id, version=0)
    assert caught.value.code == error_codes.INCIDENT_NOT_OPEN


def test_wrong_version_is_409(session: Session) -> None:
    merge = _merge()
    first = _place(session, merge, 0)
    manager = make_work_order_manager(session)
    draft = manager.draft(first.incident_id, actor_name=ACTOR).view.record

    with pytest.raises(ApiError) as caught:
        manager.refresh(draft.id, version=7)

    assert caught.value.code == error_codes.VERSION_CONFLICT


LLM_TEXT = "A large oak is down across Maple near the school."


def _llm() -> FakeVisionModel:
    return FakeVisionModel([{"description": LLM_TEXT}], model_name="gemini-test")


def test_a_fresh_draft_keeps_its_description_and_spends_no_call(session: Session) -> None:
    """Refreshing a draft that isn't stale must not spend quota on a new description."""
    incident_id = seed_open(session)
    draft = make_work_order_manager(session).draft(incident_id, actor_name=ACTOR).view.record
    model = _llm()

    outcome = make_work_order_manager(session, model).refresh(draft.id, version=0)

    assert model.calls == []
    assert llm_calls(session) == []
    assert outcome.view.record.description == draft.description
    assert outcome.view.record.description_source is DescriptionSource.TEMPLATE
    assert "description" not in outcome.changes.updated


def _earlier_today() -> datetime:
    now = datetime.now(UTC)
    return max(now - timedelta(minutes=2), now.replace(hour=0, minute=0, second=0, microsecond=0))


def _pause(session: Session, reason: ExtractionPauseReason) -> None:
    ExtractionPauseRepository(session).set_paused(reason, datetime.now(UTC) + timedelta(hours=1))
    session.commit()


def _reserve_reached(session: Session) -> None:
    # Budget 200 - reserve 20, spent outside the per-minute window.
    session.add(make_work_order_llm_call(gemini_calls=180, created_at=_earlier_today()))
    session.commit()


@pytest.mark.parametrize(
    "block",
    [
        lambda s: _pause(s, ExtractionPauseReason.DAILY_BUDGET),
        lambda s: _pause(s, ExtractionPauseReason.RATE_LIMIT),
        _reserve_reached,
    ],
    ids=["paused_daily_budget", "paused_rate_limit", "reserve_reached"],
)
def test_refresh_obeys_the_pause_and_the_budget(session: Session, block: Any) -> None:
    incident_id = seed_open(session)
    draft = make_work_order_manager(session).draft(incident_id, actor_name=ACTOR).view.record
    bump_incident(session, incident_id)
    block(session)
    before = len(llm_calls(session))
    model = _llm()

    outcome = make_work_order_manager(session, model, work_order_use_llm=True).refresh(
        draft.id, version=0
    )

    assert outcome.view.record.description_source is DescriptionSource.TEMPLATE
    assert model.calls == []
    assert len(llm_calls(session)) == before
    assert outcome.view.staleness.is_stale is False


def test_refresh_rechecks_the_order_under_its_lock(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    """The order is approved elsewhere while the model writes: the refresh must see it."""
    incident_id = seed_open(session)
    draft = make_work_order_manager(session).draft(incident_id, actor_name=ACTOR).view.record
    bump_incident(session, incident_id)

    def approve_elsewhere(request: ModelRequest) -> str:
        with session_factory() as other:
            other.execute(
                update(WorkOrder)
                .where(WorkOrder.id == draft.id)
                .values(
                    status=WorkOrderStatus.APPROVED.value,
                    decided_by="Alex",
                    decided_at=datetime.now(UTC),
                    version=WorkOrder.version + 1,
                )
            )
            other.commit()
        return json.dumps({"description": LLM_TEXT})

    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session, FakeVisionModel([approve_elsewhere])).refresh(
            draft.id, version=0
        )

    assert caught.value.code == error_codes.WORK_ORDER_NOT_DRAFT
    session.expire_all()
    row = session.scalars(select(WorkOrder).where(WorkOrder.id == draft.id)).one()
    assert row.status == WorkOrderStatus.APPROVED.value
    assert row.version == 1
    assert row.description == draft.description
    assert row.incident_version == draft.incident_version
