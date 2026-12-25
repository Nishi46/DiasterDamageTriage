"""`IncidentDetailManager.get`: the detail built from real rows and the real merge manager."""

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import pytest
from sqlalchemy import event, select, update
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.domain import error_codes
from app.domain.enums import Actor, EventKind, IncidentStatus
from app.domain.incident_detail import WorkOrderSummary
from app.domain.incidents import DefaultPriorityScale, PriorityBand
from app.managers.incident_detail_manager import IncidentDetailManager, NoWorkOrders
from app.models.incidents import Incident, IncidentEvent
from app.repositories.incident_detail_repository import IncidentDetailRepository
from tests.factories import ReportSpec, seed_incident
from tests.merge.helpers import (
    TOWN,
    Placed,
    make_manager,
    metres_east,
    place_report,
    unit_vector,
)

T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
BASE = unit_vector(11)
MIN_CONFIDENCE = 0.4


def _manager(
    session: Session, work_orders: Any = None, max_score: int = 100
) -> IncidentDetailManager:
    return IncidentDetailManager(
        repository=IncidentDetailRepository(session),
        work_orders=work_orders or NoWorkOrders(),
        priority_scale=DefaultPriorityScale(score=max_score),
        min_confidence=MIN_CONFIDENCE,
    )


def _place(session: Session, metres: float, minutes: int = 0) -> Placed:
    """Committed, so each placement's events get their own `now()`."""
    merge, _ = make_manager()
    placed = place_report(
        session,
        merge,
        at=metres_east(TOWN, metres),
        embedding=BASE,
        received_at=T0 + timedelta(minutes=minutes),
    )
    session.commit()
    return placed


def _fails(manager: IncidentDetailManager, incident_id: uuid.UUID, code: str, status: int) -> None:
    with pytest.raises(ApiError) as raised:
        manager.get(incident_id)
    assert raised.value.code == code
    assert raised.value.status == status


def test_reports_oldest_first_with_evidence_and_history_newest_first(session: Session) -> None:
    first = _place(session, 0)
    second = _place(session, 30, minutes=1)
    assert second.incident_id == first.incident_id

    detail = _manager(session).get(first.incident_id)

    assert [r.row.id for r in detail.reports] == [first.report_id, second.report_id]
    assert detail.reports[0].merge_evidence is None
    evidence = detail.reports[1].merge_evidence
    assert evidence is not None
    assert evidence.matched_report_id == first.report_id
    assert evidence.matched_report_submitted_at is not None
    assert evidence.distance_m is not None
    assert [h.event.kind for h in detail.history] == [EventKind.MERGE, EventKind.CREATE]
    assert [h.can_undo for h in detail.history] == [True, False]
    assert detail.redirected_from is None
    assert detail.work_order is None
    assert detail.min_confidence == MIN_CONFIDENCE


def test_matched_report_that_moved_away_keeps_its_time(session: Session) -> None:
    first = _place(session, 0)
    second = _place(session, 30)
    third = _place(session, 60)
    merge, _ = make_manager()
    merge.split(
        session,
        incident_id=first.incident_id,
        report_ids=[first.report_id],
        actor=Actor.DISPATCHER,
    )

    detail = _manager(session).get(first.incident_id)

    by_id = {r.row.id: r for r in detail.reports}
    assert set(by_id) == {second.report_id, third.report_id}
    evidence = by_id[second.report_id].merge_evidence
    assert evidence is not None
    assert evidence.matched_report_id == first.report_id
    assert evidence.matched_report_submitted_at is not None


def test_merged_incident_redirects(session: Session) -> None:
    survivor = seed_incident(session)
    merged = seed_incident(session, status=IncidentStatus.MERGED, merged_into_id=survivor.id)

    detail = _manager(session).get(merged.id)

    assert detail.header.id == survivor.id
    assert detail.redirected_from == merged.id


def test_unknown_incident_is_404(session: Session) -> None:
    _fails(_manager(session), uuid.uuid4(), error_codes.INCIDENT_NOT_FOUND, HTTPStatus.NOT_FOUND)


def test_soft_deleted_incident_is_404(session: Session) -> None:
    deleted = seed_incident(session, deleted_at=T0)

    _fails(_manager(session), deleted.id, error_codes.INCIDENT_NOT_FOUND, HTTPStatus.NOT_FOUND)


def test_chain_to_a_deleted_survivor_is_404(session: Session) -> None:
    survivor = seed_incident(session, deleted_at=T0)
    merged = seed_incident(session, status=IncidentStatus.MERGED, merged_into_id=survivor.id)

    _fails(_manager(session), merged.id, error_codes.INCIDENT_NOT_FOUND, HTTPStatus.NOT_FOUND)


def test_chain_loop_is_500_and_logged(session: Session, caplog: pytest.LogCaptureFixture) -> None:
    a = seed_incident(session, status=IncidentStatus.MERGED)
    b = seed_incident(session, status=IncidentStatus.MERGED, merged_into_id=a.id)
    session.execute(update(Incident).where(Incident.id == a.id).values(merged_into_id=b.id))

    with caplog.at_level(logging.ERROR, logger="app.managers.incident_detail_manager"):
        _fails(
            _manager(session),
            a.id,
            error_codes.MERGE_CHAIN_INVALID,
            HTTPStatus.INTERNAL_SERVER_ERROR,
        )

    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert str(a.id) in errors[0].getMessage()
    assert str(b.id) in errors[0].getMessage()


@pytest.mark.parametrize(
    ("priority", "points", "band", "capped"),
    [(82, [30, 20], PriorityBand.HIGH, False), (90, [60, 50], PriorityBand.HIGH, True)],
)
def test_band_and_capped_come_from_the_scale(
    session: Session, priority: int, points: list[int], band: PriorityBand, capped: bool
) -> None:
    incident = seed_incident(
        session,
        priority=priority,
        reasons=[{"code": f"R{p}", "label": "r", "points": p} for p in points],
    )

    detail = _manager(session, max_score=90).get(incident.id)

    assert detail.priority_band is band
    assert detail.priority_capped is capped


def test_unranked_has_no_band(session: Session) -> None:
    incident = seed_incident(session, priority=None)

    assert _manager(session).get(incident.id).priority_band is None


class FakeWorkOrders:
    def __init__(self, summary: WorkOrderSummary) -> None:
        self.summary = summary
        self.asked: list[uuid.UUID] = []

    def summary_for(self, incident_id: uuid.UUID) -> WorkOrderSummary | None:
        self.asked.append(incident_id)
        return self.summary


def test_a_readers_work_order_is_passed_through(session: Session) -> None:
    incident = seed_incident(session)
    summary = WorkOrderSummary(
        id=uuid.uuid4(),
        status="draft",
        is_stale=False,
        stale_reason=None,
        drafted_at=T0,
        decided_by=None,
        decided_at=None,
        rejection_reason=None,
        description_source="template",
        can_draft=False,
    )
    reader = FakeWorkOrders(summary)

    detail = _manager(session, work_orders=reader).get(incident.id)

    assert detail.work_order == summary
    assert reader.asked == [incident.id]


def test_closed_incident_with_no_reports(session: Session) -> None:
    incident = seed_incident(
        session, status=IncidentStatus.CLOSED, closed_reason="invalid", reports=[]
    )

    detail = _manager(session).get(incident.id)

    assert detail.header.status is IncidentStatus.CLOSED
    assert detail.reports == []


@contextmanager
def _count_queries(session: Session) -> Iterator[list[str]]:
    statements: list[str] = []
    engine = session.get_bind()

    def record(*args: Any) -> None:
        statements.append(str(args[2]))

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


def test_forty_reports_one_round_of_queries(session: Session) -> None:
    small = seed_incident(session, reports=[ReportSpec()])
    large = seed_incident(session, reports=[ReportSpec() for _ in range(40)])
    session.flush()
    manager = _manager(session)

    with _count_queries(session) as for_small:
        manager.get(small.id)
    with _count_queries(session) as for_large:
        detail = manager.get(large.id)

    assert len(detail.reports) == 40
    assert len(for_large) == len(for_small)


def test_history_holds_every_event_kind_on_the_incident(session: Session) -> None:
    first = _place(session, 0)
    _place(session, 30)
    join = session.scalars(
        select(IncidentEvent).where(IncidentEvent.kind == EventKind.MERGE.value)
    ).one()
    merge, _ = make_manager()
    merge.undo(session, incident_id=first.incident_id, event_id=join.id, actor=Actor.DISPATCHER)

    detail = _manager(session).get(first.incident_id)

    kinds = [h.event.kind for h in detail.history]
    assert set(kinds) == {EventKind.CREATE, EventKind.MERGE, EventKind.UNDO}
    undone = next(h for h in detail.history if h.event.id == join.id)
    assert undone.can_undo is False
    assert undone.event.undone_by_event_id is not None
