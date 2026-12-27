"""`WorkOrderManager.update` (Feature 8, task 14)."""

import uuid
from http import HTTPStatus

import pytest
from sqlalchemy.orm import Session

from app.api.errors import VALIDATION_ERROR_CODE, ApiError
from app.domain import error_codes
from app.domain.work_orders import WorkOrderRecord
from tests.work_order_helpers import ACTOR, make_work_order_manager, seed_open


def _draft(session: Session) -> WorkOrderRecord:
    incident_id = seed_open(session)
    return make_work_order_manager(session).draft(incident_id, actor_name=ACTOR).view.record


def test_changed_fields_are_marked_edited_and_the_version_rises(session: Session) -> None:
    record = _draft(session)

    view = make_work_order_manager(session).update(
        record.id,
        version=0,
        edits={"description": "Edited by hand.", "equipment": ["chainsaw", "cones"]},
    )

    assert view.record.description == "Edited by hand."
    assert view.record.equipment == ("chainsaw", "cones")
    assert view.record.edited_fields == ("description", "equipment")
    assert view.record.version == 1


def test_resending_unchanged_values_writes_nothing(session: Session) -> None:
    """A no-op save returns the order as it is: no write, no version bump."""
    record = _draft(session)

    view = make_work_order_manager(session).update(
        record.id, version=0, edits={"title": record.title, "equipment": list(record.equipment)}
    )

    assert view.record.edited_fields == ()
    assert view.record.version == 0
    assert view.record.updated_at == record.updated_at


def test_an_empty_edit_writes_nothing(session: Session) -> None:
    record = _draft(session)

    view = make_work_order_manager(session).update(record.id, version=0, edits={})

    assert view.record.version == 0


def test_a_no_op_with_an_old_version_is_still_a_conflict(session: Session) -> None:
    record = _draft(session)
    manager = make_work_order_manager(session)
    manager.update(record.id, version=0, edits={"title": "Tree on Maple"})

    with pytest.raises(ApiError) as caught:
        manager.update(record.id, version=0, edits={"title": "Tree on Maple"})

    assert caught.value.code == error_codes.VERSION_CONFLICT


def test_later_edits_append_without_repeats(session: Session) -> None:
    record = _draft(session)
    manager = make_work_order_manager(session)
    manager.update(record.id, version=0, edits={"equipment": ["saw"]})

    view = manager.update(
        record.id, version=1, edits={"title": "Tree on Maple", "equipment": ["saw", "rope"]}
    )

    assert view.record.edited_fields == ("equipment", "title")


def test_dispatcher_notes_can_be_set_and_cleared(session: Session) -> None:
    record = _draft(session)
    manager = make_work_order_manager(session)
    manager.update(record.id, version=0, edits={"dispatcher_notes": "Call the school first."})

    view = manager.update(record.id, version=1, edits={"dispatcher_notes": None})

    assert view.record.dispatcher_notes is None
    assert view.record.edited_fields == ("dispatcher_notes",)


def test_an_unknown_crew_is_422(session: Session) -> None:
    record = _draft(session)

    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session).update(
            record.id, version=0, edits={"crew_type": "boat_crew"}
        )

    assert caught.value.code == VALIDATION_ERROR_CODE
    assert caught.value.status == HTTPStatus.UNPROCESSABLE_ENTITY
    assert caught.value.details[0].field == "crew_type"


def test_a_listed_crew_is_accepted(session: Session) -> None:
    record = _draft(session)

    view = make_work_order_manager(session).update(
        record.id, version=0, edits={"crew_type": "utility_liaison"}
    )

    assert view.record.crew_type == "utility_liaison"


@pytest.mark.parametrize("field", ["equipment", "safety_notes"])
def test_duplicate_items_are_422(session: Session, field: str) -> None:
    record = _draft(session)

    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session).update(record.id, version=0, edits={field: ["a", "a"]})

    assert caught.value.code == VALIDATION_ERROR_CODE
    assert caught.value.details[0].field == field


def test_stale_version_is_conflict_and_changes_nothing(session: Session) -> None:
    """Edge 7: the second save loses; nothing is merged silently."""
    record = _draft(session)
    manager = make_work_order_manager(session)
    manager.update(record.id, version=0, edits={"title": "First save"})

    with pytest.raises(ApiError) as caught:
        manager.update(record.id, version=0, edits={"title": "Second save"})

    assert caught.value.code == error_codes.VERSION_CONFLICT
    assert caught.value.status == HTTPStatus.CONFLICT
    after = manager.read(record.id).record
    assert after.title == "First save"
    assert after.version == 1


def test_an_approved_order_is_not_a_draft(session: Session) -> None:
    record = _draft(session)
    manager = make_work_order_manager(session)
    manager.approve(record.id, version=0, actor_name=ACTOR)

    with pytest.raises(ApiError) as caught:
        manager.update(record.id, version=1, edits={"title": "Too late"})

    assert caught.value.code == error_codes.WORK_ORDER_NOT_DRAFT


def test_a_missing_order_is_404(session: Session) -> None:
    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session).update(uuid.uuid4(), version=0, edits={"title": "x"})
    assert caught.value.code == error_codes.WORK_ORDER_NOT_FOUND
