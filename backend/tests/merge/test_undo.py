"""`undo`: a split of exactly the reports one merge event brought in (CLAUDE.md, decided
design). Undoing an absorption reopens the absorbed incident, so its ID stays stable."""

import uuid
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.domain import error_codes
from app.domain.enums import Actor, IncidentStatus
from app.managers.merge_manager import SpatialMergeManager
from app.models.incidents import Incident, IncidentEvent, MergeBlock
from tests.merge.helpers import (
    TOWN,
    Placed,
    count_rows,
    events,
    incident_row,
    incident_versions,
    make_manager,
    metres_east,
    place_report,
    unit_vector,
)

T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
BASE = unit_vector(41)


def _place(session: Session, manager: SpatialMergeManager, metres: float = 0) -> Placed:
    return place_report(
        session, manager, at=metres_east(TOWN, metres), embedding=BASE, received_at=T0
    )


def _join_event(session: Session, placed: Placed) -> IncidentEvent:
    """The merge event that brought this report into its incident."""
    found = session.scalars(
        select(IncidentEvent).where(
            IncidentEvent.kind == "merge",
            IncidentEvent.evidence["report_id"].astext == str(placed.report_id),
        )
    ).one()
    return found


def _absorbed_layout(
    session: Session, manager: SpatialMergeManager
) -> tuple[list[Placed], Placed, Placed]:
    """A (two reports) absorbs B (one report) when a report lands between them."""
    a = [_place(session, manager, 0), _place(session, manager, -20)]
    b = _place(session, manager, 200)
    bridge = _place(session, manager, 110)
    assert bridge.incident_id == a[0].incident_id
    assert incident_row(session, b.incident_id).status == "merged"
    return a, b, bridge


def _absorb_events(session: Session, incident_id: uuid.UUID) -> IncidentEvent:
    return session.scalars(
        select(IncidentEvent).where(
            IncidentEvent.incident_id == incident_id,
            IncidentEvent.kind == "merge",
            IncidentEvent.evidence["absorbed_incident_id"].astext.is_not(None),
        )
    ).one()


def test_undo_a_join_moves_those_reports_to_a_new_incident(session: Session) -> None:
    manager, spy = make_manager()
    first = _place(session, manager)
    second = _place(session, manager, 30)
    merge = _join_event(session, second)
    spy.calls.clear()

    result = manager.undo(
        session,
        incident_id=first.incident_id,
        event_id=merge.id,
        actor=Actor.DISPATCHER,
        actor_name="Dana",
        expected_version=2,
    )

    assert result.source_incident_id == first.incident_id
    assert result.restored is False
    assert result.report_ids_moved == (second.report_id,)
    assert result.report_ids_skipped == ()
    assert result.merge_blocks_created == 1
    target = result.target_incident_id
    assert incident_row(session, first.incident_id).report_count == 1
    assert incident_row(session, first.incident_id).version == 3
    assert incident_row(session, target).report_count == 1
    undo = events(session, first.incident_id)[-1]
    assert (undo.kind, undo.actor, undo.reverses_event_id) == ("undo", "dispatcher", merge.id)
    assert undo.evidence["report_ids_moved"] == [str(second.report_id)]
    assert undo.evidence["report_ids_skipped"] == []
    assert undo.evidence["target_incident_id"] == str(target)
    assert undo.evidence["restored"] is False
    assert undo.evidence["blocks_written"] == 1
    assert undo.evidence["actor_name"] == "Dana"
    [create] = events(session, target)
    assert create.evidence["reason"] == "undo"
    assert create.evidence["source_incident_id"] == str(first.incident_id)
    assert [sorted(call) for call in spy.calls] == [sorted([first.incident_id, target])]

    # The next nearby report doesn't bring them back together.
    nearby = _place(session, manager, 10)
    assert nearby.incident_id in {first.incident_id, target}
    assert incident_row(session, first.incident_id).status == "open"
    assert incident_row(session, target).status == "open"


def test_undo_an_absorb_reopens_the_original_incident(session: Session) -> None:
    manager, spy = make_manager()
    a, b, bridge = _absorbed_layout(session, manager)
    a_id, b_id = a[0].incident_id, b.incident_id
    survivor_half, absorbed_half = _absorb_events(session, a_id), _absorb_events(session, b_id)
    spy.calls.clear()

    result = manager.undo(
        session, incident_id=a_id, event_id=survivor_half.id, actor=Actor.DISPATCHER
    )

    assert result.restored is True
    assert result.target_incident_id == b_id
    assert result.report_ids_moved == (b.report_id,)
    assert result.merge_blocks_created == 3
    restored, survivor = incident_row(session, b_id), incident_row(session, a_id)
    assert (restored.status, restored.merged_into_id, restored.report_count) == ("open", None, 1)
    assert survivor.report_count == 3  # the bridging report stays
    assert bridge.report_id not in result.report_ids_moved
    undo_a, undo_b = events(session, a_id)[-1], events(session, b_id)[-1]
    assert (undo_a.kind, undo_a.reverses_event_id) == ("undo", survivor_half.id)
    assert (undo_b.kind, undo_b.reverses_event_id) == ("undo", absorbed_half.id)
    assert undo_b.evidence["restored"] is True
    assert [sorted(call) for call in spy.calls] == [sorted([a_id, b_id])]

    # Neither half can be undone again, and the next nearby report doesn't re-merge them.
    for incident_id, half in ((a_id, survivor_half), (b_id, absorbed_half)):
        with pytest.raises(ApiError):
            manager.undo(session, incident_id=incident_id, event_id=half.id, actor=Actor.DISPATCHER)
    _place(session, manager, 110)
    assert incident_row(session, b_id).status == "open"


def test_undo_absorb_restores_original_incident_id(session: Session) -> None:
    manager, _ = make_manager()
    a, b, _ = _absorbed_layout(session, manager)

    result = manager.undo(
        session,
        incident_id=a[0].incident_id,
        event_id=_absorb_events(session, a[0].incident_id).id,
        actor=Actor.DISPATCHER,
    )

    assert result.target_incident_id == b.incident_id
    session.expire_all()
    open_ids = set(session.scalars(select(Incident.id).where(Incident.status == "open")))
    assert open_ids == {a[0].incident_id, b.incident_id}


def test_undo_old_merge_moves_only_its_reports(session: Session) -> None:
    manager, _ = make_manager()
    first = _place(session, manager)
    second = _place(session, manager, 10)
    third = _place(session, manager, 20)

    result = manager.undo(
        session,
        incident_id=first.incident_id,
        event_id=_join_event(session, second).id,
        actor=Actor.DISPATCHER,
    )

    assert result.report_ids_moved == (second.report_id,)
    assert incident_row(session, first.incident_id).report_count == 2
    assert third.incident_id == first.incident_id


def test_reports_split_off_later_are_skipped(session: Session) -> None:
    # A (three reports) absorbs B (two); one of B's reports is split off the survivor
    # before the undo, so only the other one goes back.
    manager, _ = make_manager()
    a = [_place(session, manager, metres) for metres in (0, -20, -40)]
    b = [_place(session, manager, 200), _place(session, manager, 210)]
    bridge = _place(session, manager, 110)
    a_id = a[0].incident_id
    assert bridge.incident_id == a_id
    manager.split(session, incident_id=a_id, report_ids=[b[0].report_id], actor=Actor.DISPATCHER)

    result = manager.undo(
        session,
        incident_id=a_id,
        event_id=_absorb_events(session, a_id).id,
        actor=Actor.DISPATCHER,
    )

    assert result.report_ids_moved == (b[1].report_id,)
    assert result.report_ids_skipped == (b[0].report_id,)
    assert incident_row(session, b[1].incident_id).report_count == 1


def _fails(
    session: Session, manager: SpatialMergeManager, code: str, status: HTTPStatus, **kwargs: Any
) -> None:
    before, versions = count_rows(session), incident_versions(session)
    with pytest.raises(ApiError) as caught:
        manager.undo(session, actor=Actor.DISPATCHER, **kwargs)
    assert (caught.value.code, caught.value.status) == (code, status)
    session.expire_all()
    assert count_rows(session) == before
    assert incident_versions(session) == versions


def test_nothing_to_undo_changes_nothing(session: Session) -> None:
    manager, _ = make_manager()
    first = _place(session, manager)
    second = _place(session, manager, 10)
    _place(session, manager, 20)
    manager.split(
        session,
        incident_id=first.incident_id,
        report_ids=[second.report_id],
        actor=Actor.DISPATCHER,
    )

    _fails(
        session,
        manager,
        error_codes.NOTHING_TO_UNDO,
        HTTPStatus.CONFLICT,
        incident_id=first.incident_id,
        event_id=_join_event(session, second).id,
    )


def test_undo_twice_is_already_undone(session: Session) -> None:
    manager, _ = make_manager()
    first = _place(session, manager)
    second = _place(session, manager, 10)
    _place(session, manager, 20)
    merge = _join_event(session, second)
    manager.undo(session, incident_id=first.incident_id, event_id=merge.id, actor=Actor.DISPATCHER)

    _fails(
        session,
        manager,
        error_codes.ALREADY_UNDONE,
        HTTPStatus.CONFLICT,
        incident_id=first.incident_id,
        event_id=merge.id,
    )


def test_undo_that_would_empty_the_incident(session: Session) -> None:
    # After the first report is split off, the joined report is the only member left.
    manager, _ = make_manager()
    first = _place(session, manager)
    second = _place(session, manager, 10)
    manager.split(
        session,
        incident_id=first.incident_id,
        report_ids=[first.report_id],
        actor=Actor.DISPATCHER,
    )

    _fails(
        session,
        manager,
        error_codes.SPLIT_WOULD_EMPTY_INCIDENT,
        HTTPStatus.BAD_REQUEST,
        incident_id=first.incident_id,
        event_id=_join_event(session, second).id,
    )


@pytest.mark.parametrize("which", ["create", "other_incident", "absorbed_half"])
def test_events_that_are_not_undoable(session: Session, which: str) -> None:
    manager, _ = make_manager()
    a, b, _ = _absorbed_layout(session, manager)
    a_id, b_id = a[0].incident_id, b.incident_id
    event_id, incident_id = {
        "create": (events(session, a_id)[0].id, a_id),
        "other_incident": (_absorb_events(session, a_id).id, b_id),
        "absorbed_half": (_absorb_events(session, b_id).id, b_id),
    }[which]

    _fails(
        session,
        manager,
        error_codes.EVENT_NOT_UNDOABLE,
        HTTPStatus.BAD_REQUEST,
        incident_id=incident_id,
        event_id=event_id,
    )


def test_unknown_event(session: Session) -> None:
    manager, _ = make_manager()
    first = _place(session, manager)

    _fails(
        session,
        manager,
        error_codes.EVENT_NOT_FOUND,
        HTTPStatus.NOT_FOUND,
        incident_id=first.incident_id,
        event_id=uuid.uuid4(),
    )


def test_unknown_incident(session: Session) -> None:
    manager, _ = make_manager()

    _fails(
        session,
        manager,
        error_codes.INCIDENT_NOT_FOUND,
        HTTPStatus.NOT_FOUND,
        incident_id=uuid.uuid4(),
        event_id=uuid.uuid4(),
    )


def test_closed_incident(session: Session) -> None:
    manager, _ = make_manager()
    first = _place(session, manager)
    second = _place(session, manager, 10)
    session.execute(
        update(Incident)
        .where(Incident.id == first.incident_id)
        .values(status=IncidentStatus.CLOSED, closed_reason="resolved")
    )

    _fails(
        session,
        manager,
        error_codes.INCIDENT_CLOSED,
        HTTPStatus.CONFLICT,
        incident_id=first.incident_id,
        event_id=_join_event(session, second).id,
    )


def test_stale_expected_version(session: Session) -> None:
    manager, _ = make_manager()
    first = _place(session, manager)
    second = _place(session, manager, 10)

    _fails(
        session,
        manager,
        error_codes.VERSION_CONFLICT,
        HTTPStatus.CONFLICT,
        incident_id=first.incident_id,
        event_id=_join_event(session, second).id,
        expected_version=1,
    )


def test_blocks_are_never_removed_by_undo(session: Session) -> None:
    manager, _ = make_manager()
    first = _place(session, manager)
    second = _place(session, manager, 10)

    manager.undo(
        session,
        incident_id=first.incident_id,
        event_id=_join_event(session, second).id,
        actor=Actor.DISPATCHER,
    )

    assert session.scalars(select(MergeBlock.deleted_at)).all() == [None]


@pytest.mark.parametrize("change", ["reopened", "merged_elsewhere"])
def test_undo_an_absorb_whose_absorbed_incident_moved_on_is_a_conflict(
    session: Session, change: str
) -> None:
    manager, _ = make_manager()
    a, b, _ = _absorbed_layout(session, manager)
    a_id, b_id = a[0].incident_id, b.incident_id
    if change == "reopened":
        values: dict[str, Any] = {"status": IncidentStatus.OPEN, "merged_into_id": None}
    else:
        elsewhere = _place(session, manager, 5_000)
        values = {"status": IncidentStatus.MERGED, "merged_into_id": elsewhere.incident_id}
    session.execute(update(Incident).where(Incident.id == b_id).values(**values))

    _fails(
        session,
        manager,
        error_codes.VERSION_CONFLICT,
        HTTPStatus.CONFLICT,
        incident_id=a_id,
        event_id=_absorb_events(session, a_id).id,
    )
    session.expire_all()
    absorbed = incident_row(session, b_id)
    assert (absorbed.status, absorbed.merged_into_id) == (
        values["status"],
        values["merged_into_id"],
    )
