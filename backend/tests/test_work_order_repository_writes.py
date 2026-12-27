"""`WorkOrderRepository` writes and the slot read (Feature 8, task 12)."""

import time
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session

from app.domain.enums import DescriptionSource, WorkOrderStatus
from app.domain.work_orders import DescriptionResult
from app.repositories.work_order_repository import WorkOrderNotDraft, WorkOrderRepository
from tests.factories import make_work_order
from tests.test_work_order_repository import structured


def _draft(session: Session, **overrides: object) -> uuid.UUID:
    order = make_work_order(uuid.uuid4(), **overrides)
    session.add(order)
    session.commit()
    return order.id


def test_apply_update_sets_only_the_given_columns(session: Session) -> None:
    order_id = _draft(session, location_note="Main St", dispatcher_notes="call first")
    repo = WorkOrderRepository(session)

    record = repo.apply_update(
        order_id,
        {"description": "Edited.", "equipment": ["saw", "cones"]},
        edited=("description", "equipment"),
    )

    assert record.description == "Edited."
    assert record.equipment == ("saw", "cones")
    assert record.edited_fields == ("description", "equipment")
    assert record.location_note == "Main St"
    assert record.dispatcher_notes == "call first"
    assert record.title == "Fallen tree — Main St (1 report)"
    assert record.version == 1


def test_apply_update_can_clear_an_optional_field(session: Session) -> None:
    order_id = _draft(session, dispatcher_notes="call first")

    record = WorkOrderRepository(session).apply_update(
        order_id, {"dispatcher_notes": None}, edited=("dispatcher_notes",)
    )

    assert record.dispatcher_notes is None


def test_apply_refresh_keeps_notes_and_edits_and_moves_drafted_at(session: Session) -> None:
    order_id = _draft(
        session,
        dispatcher_notes="call first",
        edited_fields=["equipment"],
        equipment=["my saw"],
    )
    repo = WorkOrderRepository(session)
    before = repo.by_id(order_id)
    assert before is not None
    session.commit()
    time.sleep(0.01)
    fields = structured(title="Fallen tree — Main St (2 reports)", report_count=2, priority=70)
    llm = DescriptionResult(
        text="New text.", source=DescriptionSource.LLM, model="gemini", prompt_version="wo-v1"
    )

    record = repo.apply_refresh(
        order_id, fields=fields, description=llm, incident_version=5, skip=("equipment",)
    )
    session.commit()

    assert record.title == "Fallen tree — Main St (2 reports)"
    assert record.priority == 70
    assert record.description == "New text."
    assert record.description_source is DescriptionSource.LLM
    assert record.description_model == "gemini"
    assert record.incident_version == 5
    assert record.incident_report_count == 2
    assert record.equipment == ("my saw",)
    assert record.edited_fields == ("equipment",)
    assert record.dispatcher_notes == "call first"
    assert record.drafted_at > before.drafted_at
    assert record.version == before.version + 1


def test_apply_refresh_without_a_description_keeps_the_old_one(session: Session) -> None:
    order_id = _draft(
        session,
        description="Mine.",
        description_source="llm",
        description_model="gemini",
        prompt_version="wo-v1",
        edited_fields=["description"],
    )

    record = WorkOrderRepository(session).apply_refresh(
        order_id, fields=structured(), description=None, incident_version=2, skip=("description",)
    )

    assert record.description == "Mine."
    assert record.description_source is DescriptionSource.LLM
    assert record.description_model == "gemini"


def test_decide_approve_and_reject_satisfy_the_checks(session: Session) -> None:
    repo = WorkOrderRepository(session)
    approved = repo.decide(
        _draft(session), status=WorkOrderStatus.APPROVED, actor="Sam", reason=None
    )
    rejected = repo.decide(
        _draft(session), status=WorkOrderStatus.REJECTED, actor="Ana", reason="Duplicate"
    )
    session.commit()

    assert approved.status is WorkOrderStatus.APPROVED
    assert approved.decided_by == "Sam"
    assert approved.decided_at is not None
    assert approved.rejection_reason is None
    assert approved.version == 1
    assert rejected.status is WorkOrderStatus.REJECTED
    assert rejected.decided_by == "Ana"
    assert rejected.rejection_reason == "Duplicate"
    assert rejected.version == 1


def test_slot_prefers_the_draft_over_a_newer_rejected_order(session: Session) -> None:
    incident_id = uuid.uuid4()
    draft = make_work_order(incident_id, created_at=datetime(2026, 1, 1, tzinfo=UTC))
    rejected = make_work_order(incident_id, status=WorkOrderStatus.REJECTED)
    session.add_all([draft, rejected])
    session.commit()
    repo = WorkOrderRepository(session)

    slot = repo.slot_for(incident_id)

    assert slot is not None and slot.id == draft.id


def test_slot_without_a_draft_is_the_newest_decided(session: Session) -> None:
    incident_id = uuid.uuid4()
    old = make_work_order(
        incident_id, status=WorkOrderStatus.APPROVED, created_at=datetime(2026, 1, 1, tzinfo=UTC)
    )
    new = make_work_order(incident_id, status=WorkOrderStatus.REJECTED)
    session.add_all([old, new])
    session.commit()

    slot = WorkOrderRepository(session).slot_for(incident_id)

    assert slot is not None and slot.id == new.id
    assert WorkOrderRepository(session).slot_for(uuid.uuid4()) is None


@pytest.mark.parametrize("status", [WorkOrderStatus.APPROVED, WorkOrderStatus.REJECTED])
@pytest.mark.parametrize("write", ["update", "refresh", "decide"])
def test_a_decided_order_is_never_written(
    session: Session, status: WorkOrderStatus, write: str
) -> None:
    """A second line of defence behind the manager's checks: the UPDATE only matches a draft."""
    order_id = _draft(session, status=status)
    repo = WorkOrderRepository(session)

    with pytest.raises(WorkOrderNotDraft):
        if write == "update":
            repo.apply_update(order_id, {"title": "Edited"}, edited=("title",))
        elif write == "refresh":
            repo.apply_refresh(
                order_id, fields=structured(), description=None, incident_version=2, skip=()
            )
        else:
            repo.decide(order_id, status=WorkOrderStatus.APPROVED, actor="Sam", reason=None)

    session.rollback()
    record = repo.by_id(order_id)
    assert record is not None
    assert record.status is status
    assert record.version == 0


def test_a_soft_deleted_draft_is_never_written(session: Session) -> None:
    order_id = _draft(session, deleted_at=datetime.now(UTC))

    with pytest.raises(WorkOrderNotDraft):
        WorkOrderRepository(session).apply_update(order_id, {"title": "Edited"}, edited=())
