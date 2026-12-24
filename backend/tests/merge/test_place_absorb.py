"""A report that connects two incidents absorbs one into the other (spec, Algorithm 7-8).

Layout: incident A has two reports at 0 m and 20 m west; incident B has one at 200 m east,
too far from A to have merged. The new report at 110 m east passes both, and is closer to
B, so B wins the ranking; A has more reports, so A survives.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import EventKind
from app.managers.merge_manager import SpatialMergeManager
from app.models.incidents import IncidentReport
from tests.merge.helpers import (
    TOWN,
    Placed,
    add_report,
    block,
    events,
    incident_row,
    make_manager,
    metres_east,
    place_report,
    unit_vector,
)

T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
BASE = unit_vector(21)


def _layout(session: Session, manager: SpatialMergeManager) -> tuple[list[Placed], list[Placed]]:
    a = [
        place_report(session, manager, at=TOWN, embedding=BASE, received_at=T0),
        place_report(session, manager, at=metres_east(TOWN, -20), embedding=BASE, received_at=T0),
    ]
    b = [place_report(session, manager, at=metres_east(TOWN, 200), embedding=BASE, received_at=T0)]
    assert a[0].incident_id == a[1].incident_id != b[0].incident_id
    return a, b


def _links(session: Session, report_id: uuid.UUID) -> list[IncidentReport]:
    session.expire_all()
    return list(
        session.scalars(
            select(IncidentReport)
            .where(IncidentReport.report_id == report_id)
            .order_by(IncidentReport.deleted_at.nulls_first())
        )
    )


def test_a_bridging_report_absorbs_the_smaller_incident(session: Session) -> None:
    manager, spy = make_manager()
    a, b = _layout(session, manager)
    a_id, b_id = a[0].incident_id, b[0].incident_id
    spy.calls.clear()

    bridge = place_report(
        session, manager, at=metres_east(TOWN, 110), embedding=BASE, received_at=T0
    )

    assert bridge.incident_id == a_id
    assert bridge.result.event_kind is EventKind.MERGE
    survivor, absorbed = incident_row(session, a_id), incident_row(session, b_id)
    assert absorbed.status == "merged"
    assert absorbed.merged_into_id == a_id
    assert survivor.status == "open"
    assert survivor.report_count == 4
    assert survivor.version == 3  # placed, joined by a[1], then this operation
    assert absorbed.version == 2

    join, absorb_a = events(session, a_id)[-2:]
    [*_, absorb_b] = events(session, b_id)
    assert {join.kind, absorb_a.kind, absorb_b.kind} == {"merge"}
    if join.evidence["absorbed_incident_id"] is not None:
        join, absorb_a = absorb_a, join
    # The report joined: matched with B's member, the winner; A is the runner-up.
    assert join.evidence["report_ids"] == [str(bridge.report_id)]
    assert join.evidence["matched_report_id"] == str(b[0].report_id)
    assert join.evidence["candidate_count"] == 2
    assert join.evidence["runner_up"]["incident_id"] == str(a_id)
    # The absorption, one event on each side, paired.
    for event in (absorb_a, absorb_b):
        assert event.evidence["absorbed_incident_id"] == str(b_id)
        assert event.evidence["survivor_incident_id"] == str(a_id)
        assert event.evidence["bridging_report_id"] == str(bridge.report_id)
        assert event.evidence["moved_report_ids"] == [str(b[0].report_id)]
        assert event.evidence["report_ids"] == [str(b[0].report_id)]
    assert absorb_a.evidence["paired_event_id"] == str(absorb_b.id)
    assert absorb_b.evidence["paired_event_id"] == str(absorb_a.id)

    active, removed = _links(session, b[0].report_id)
    assert (active.incident_id, active.added_by_event_id) == (a_id, absorb_a.id)
    assert (removed.incident_id, removed.removed_by_event_id) == (b_id, absorb_b.id)
    assert [sorted(call) for call in spy.calls] == [sorted([a_id, b_id])]


def test_cross_block_prevents_absorption(session: Session) -> None:
    manager, _ = make_manager()
    a, b = _layout(session, manager)
    block(session, a[1].report_id, b[0].report_id)

    bridge = place_report(
        session, manager, at=metres_east(TOWN, 110), embedding=BASE, received_at=T0
    )

    # The report joins the winner only.
    assert bridge.incident_id == b[0].incident_id
    assert incident_row(session, a[0].incident_id).status == "open"
    assert incident_row(session, b[0].incident_id).report_count == 2


def test_incident_merge_switched_off_joins_the_winner_only(session: Session) -> None:
    manager, _ = make_manager(merge_allow_incident_merge=False)
    a, b = _layout(session, manager)

    bridge = place_report(
        session, manager, at=metres_east(TOWN, 110), embedding=BASE, received_at=T0
    )

    assert bridge.incident_id == b[0].incident_id
    assert incident_row(session, a[0].incident_id).status == "open"
    assert events(session, b[0].incident_id)[-1].evidence["runner_up"]["incident_id"] == str(
        a[0].incident_id
    )


def test_a_member_blocked_with_the_report_excludes_its_whole_incident(
    session: Session,
) -> None:
    manager, _ = make_manager()
    a, b = _layout(session, manager)
    added = add_report(session, at=metres_east(TOWN, 110), embedding=BASE, received_at=T0)
    # a[1] is 130 m away and blocked; a[0] (110 m) would pass on its own.
    block(session, a[1].report_id, added.report_id)

    result = manager.place(session, added.report_id, added.extraction_id)

    assert result.incident_id == b[0].incident_id
    assert incident_row(session, a[0].incident_id).status == "open"
    assert events(session, b[0].incident_id)[-1].evidence["candidate_count"] == 1
