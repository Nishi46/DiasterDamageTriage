"""`WorkOrderManager.approve` and `reject` (Feature 8, task 16)."""

from collections.abc import Callable
from http import HTTPStatus
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.domain import error_codes
from app.domain.enums import EventKind, IncidentStatus, WorkOrderStatus
from app.domain.work_orders import WorkOrderRecord
from app.managers.work_order_manager import WorkOrderManager
from tests.work_order_helpers import (
    ACTOR,
    bump_incident,
    incident_version,
    make_work_order_manager,
    seed_open,
    work_order_events,
)


def _draft(session: Session) -> WorkOrderRecord:
    incident_id = seed_open(session)
    return make_work_order_manager(session).draft(incident_id, actor_name=ACTOR).view.record


def test_approving_a_fresh_draft(session: Session) -> None:
    record = _draft(session)
    version_before = incident_version(session, record.incident_id)

    view = make_work_order_manager(session).approve(record.id, version=0, actor_name="Ana")

    assert view.record.status is WorkOrderStatus.APPROVED
    assert view.record.decided_by == "Ana"
    assert view.record.decided_at is not None
    assert view.record.version == 1
    assert view.staleness.is_stale is False
    approved = work_order_events(session, record.incident_id)[-1]
    assert approved.kind == EventKind.WORK_ORDER_APPROVED.value
    assert approved.evidence == {
        "work_order_id": str(record.id),
        "actor_name": "Ana",
        "incident_version": record.incident_version,
    }
    # D4: approval doesn't close the incident, and doesn't bump it.
    assert view.incident is not None
    assert view.incident.snapshot.status is IncidentStatus.OPEN
    assert incident_version(session, record.incident_id) == version_before


ACTIONS: dict[str, Callable[[WorkOrderManager, Any], object]] = {
    "update": lambda m, r: m.update(r.id, version=1, edits={"title": "x"}),
    "refresh": lambda m, r: m.refresh(r.id, version=1),
    "approve": lambda m, r: m.approve(r.id, version=1, actor_name=ACTOR),
    "reject": lambda m, r: m.reject(r.id, version=1, reason="no", actor_name=ACTOR),
    "approve-old-version": lambda m, r: m.approve(r.id, version=0, actor_name=ACTOR),
}


@pytest.mark.parametrize("action", ACTIONS.values(), ids=ACTIONS.keys())
def test_decided_order_rejects_every_change(
    session: Session, action: Callable[[WorkOrderManager, Any], object]
) -> None:
    """Edge 9: a double click or retried request gets WORK_ORDER_NOT_DRAFT."""
    record = _draft(session)
    manager = make_work_order_manager(session)
    manager.approve(record.id, version=0, actor_name=ACTOR)

    with pytest.raises(ApiError) as caught:
        action(manager, record)

    assert caught.value.code == error_codes.WORK_ORDER_NOT_DRAFT
    assert caught.value.status == HTTPStatus.CONFLICT


def test_stale_draft_cannot_be_approved(session: Session) -> None:
    record = _draft(session)
    bump_incident(session, record.incident_id)
    manager = make_work_order_manager(session)

    with pytest.raises(ApiError) as caught:
        manager.approve(record.id, version=0, actor_name=ACTOR)

    assert caught.value.code == error_codes.WORK_ORDER_STALE
    assert caught.value.details[0].field == "stale_reason"
    assert caught.value.details[0].message == "INCIDENT_CHANGED"
    assert manager.read(record.id).record.status is WorkOrderStatus.DRAFT

    manager.refresh(record.id, version=0)
    view = manager.approve(record.id, version=1, actor_name=ACTOR)
    assert view.record.status is WorkOrderStatus.APPROVED


def test_closed_incident_is_stale_closed(session: Session) -> None:
    record = _draft(session)
    bump_incident(
        session, record.incident_id, status=IncidentStatus.CLOSED.value, closed_reason="resolved"
    )

    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session).approve(record.id, version=0, actor_name=ACTOR)

    assert caught.value.details[0].message == "INCIDENT_CLOSED"


def test_wrong_version_is_conflict(session: Session) -> None:
    record = _draft(session)

    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session).approve(record.id, version=3, actor_name=ACTOR)

    assert caught.value.code == error_codes.VERSION_CONFLICT


def test_reject_with_a_reason_then_draft_again(session: Session) -> None:
    record = _draft(session)
    manager = make_work_order_manager(session)

    view = manager.reject(
        record.id, version=0, reason="Already assigned by phone", actor_name="Ana"
    )

    assert view.record.status is WorkOrderStatus.REJECTED
    assert view.record.rejection_reason == "Already assigned by phone"
    assert view.record.decided_by == "Ana"
    rejected = work_order_events(session, record.incident_id)[-1]
    assert rejected.kind == EventKind.WORK_ORDER_REJECTED.value
    assert rejected.evidence["reason"] == "Already assigned by phone"
    assert rejected.evidence["actor_name"] == "Ana"
    again = manager.draft(record.incident_id, actor_name=ACTOR)
    assert again.created is True
    assert again.view.record.id != record.id


def test_a_stale_draft_can_be_rejected(session: Session) -> None:
    record = _draft(session)
    bump_incident(session, record.incident_id)

    view = make_work_order_manager(session).reject(
        record.id, version=0, reason="Stale", actor_name=ACTOR
    )

    assert view.record.status is WorkOrderStatus.REJECTED
    assert view.staleness.is_stale is False  # decided orders are never stale


def test_reject_with_a_wrong_version_is_conflict(session: Session) -> None:
    record = _draft(session)

    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session).reject(record.id, version=5, reason="x", actor_name=ACTOR)

    assert caught.value.code == error_codes.VERSION_CONFLICT
