"""The live stream's read of `incident_events`: a window behind the cursor, oldest first."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.domain.enums import EventKind
from app.models.incidents import IncidentEvent
from app.repositories.incident_event_repository import (
    IncidentEventFeed,
    IncidentEventRepository,
    after_statement,
)
from tests.factories import make_event, make_incident
from tests.work_order_helpers import ACTOR, make_work_order_manager, seed_open, work_order_events

T0 = datetime(2026, 12, 22, 14, 0, tzinfo=UTC)


def _event(session: Session, incident_id: uuid.UUID, at: datetime) -> IncidentEvent:
    event = make_event(incident_id, created_at=at)
    session.add(event)
    session.flush()
    return event


def _incident_id(session: Session) -> uuid.UUID:
    incident = make_incident()
    session.add(incident)
    session.flush()
    return incident.id


def test_after_returns_the_window_behind_the_cursor_oldest_first(session: Session) -> None:
    incident_id = _incident_id(session)
    _event(session, incident_id, T0 - timedelta(seconds=10))  # before the window
    newest = _event(session, incident_id, T0 + timedelta(seconds=1))
    in_window = _event(session, incident_id, T0 - timedelta(seconds=3))
    at_cursor = _event(session, incident_id, T0)
    session.commit()

    rows = IncidentEventRepository(session).after(T0, lookback_s=5, limit=10)

    assert [row.id for row in rows] == [in_window.id, at_cursor.id, newest.id]
    assert rows[0].incident_id == incident_id
    assert rows[0].created_at == in_window.created_at


def test_ties_on_created_at_are_ordered_by_id(session: Session) -> None:
    incident_id = _incident_id(session)
    events = [_event(session, incident_id, T0) for _ in range(4)]
    session.commit()

    rows = IncidentEventRepository(session).after(T0, lookback_s=1, limit=10)

    assert [row.id for row in rows] == sorted(event.id for event in events)


def test_limit_keeps_the_oldest(session: Session) -> None:
    incident_id = _incident_id(session)
    events = [_event(session, incident_id, T0 + timedelta(seconds=i)) for i in range(5)]
    session.commit()

    rows = IncidentEventRepository(session).after(T0, lookback_s=0, limit=2)

    # A zero lookback is a strict "after": the event at the cursor itself is left out.
    assert [row.id for row in rows] == [events[1].id, events[2].id]


def test_excluded_ids_are_skipped_so_a_full_window_still_moves_on(session: Session) -> None:
    incident_id = _incident_id(session)
    events = [_event(session, incident_id, T0 + timedelta(seconds=i)) for i in range(4)]
    session.commit()
    repo = IncidentEventRepository(session)

    first = repo.after(T0, lookback_s=10, limit=2)
    second = repo.after(T0, lookback_s=10, limit=2, exclude=[row.id for row in first])

    assert [row.id for row in first + second] == [event.id for event in events]


def test_the_read_uses_the_cursor_index(session: Session) -> None:
    incident_id = _incident_id(session)
    for i in range(20):
        _event(session, incident_id, T0 + timedelta(seconds=i))
    session.commit()
    session.execute(text("SET LOCAL enable_seqscan = off"))

    statement = after_statement(T0, lookback_s=5, limit=10, exclude=[uuid.uuid4()])
    compiled = statement.compile(session.get_bind(), compile_kwargs={"render_postcompile": True})
    plan = session.connection().exec_driver_sql(f"EXPLAIN {compiled}", compiled.params)

    assert "idx_incident_events_created_at_id" in "\n".join(row[0] for row in plan)


def test_db_now_is_the_database_clock(session: Session) -> None:
    # now() is the transaction's start time, which the session fixture may have
    # opened a while before this line on a loaded machine: allow it to lag, never lead.
    before = datetime.now(UTC)
    now = IncidentEventRepository(session).db_now()
    after = datetime.now(UTC)

    assert now.tzinfo is not None
    assert before - timedelta(seconds=60) < now <= after + timedelta(seconds=1)


def test_feed_opens_its_own_session_per_read(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        incident_id = _incident_id(session)
        event = _event(session, incident_id, T0)
        session.commit()
    feed = IncidentEventFeed(session_factory)

    assert [row.id for row in feed.after(T0, lookback_s=1, limit=5, exclude=())] == [event.id]
    assert feed.now().tzinfo is not None


def test_feed_yields_work_order_draft_approve_and_reject_events(
    session_factory: sessionmaker[Session],
) -> None:
    """The live stream sees Feature 8's events, so another dispatcher's page updates."""
    feed = IncidentEventFeed(session_factory)
    cursor = feed.now()
    with session_factory() as session:
        approved_id = seed_open(session)
        rejected_id = seed_open(session)
        manager = make_work_order_manager(session)
        approved = manager.draft(approved_id, actor_name=ACTOR).view.record
        manager.approve(approved.id, version=0, actor_name=ACTOR)
        rejected = manager.draft(rejected_id, actor_name=ACTOR).view.record
        manager.reject(rejected.id, version=0, reason="Duplicate", actor_name=ACTOR)
        expected = {
            (e.incident_id, e.kind, e.id)
            for incident_id in (approved_id, rejected_id)
            for e in work_order_events(session, incident_id)
        }

    seen = {row.id for row in feed.after(cursor, lookback_s=1, limit=100, exclude=())}

    assert {(i, k) for i, k, _ in expected} == {
        (approved_id, EventKind.WORK_ORDER_DRAFTED.value),
        (approved_id, EventKind.WORK_ORDER_APPROVED.value),
        (rejected_id, EventKind.WORK_ORDER_DRAFTED.value),
        (rejected_id, EventKind.WORK_ORDER_REJECTED.value),
    }
    assert {event_id for _, _, event_id in expected} <= seen
