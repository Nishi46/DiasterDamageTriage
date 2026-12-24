"""The live stream's read of `incident_events`: a window behind the cursor, oldest first."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.models.incidents import IncidentEvent
from app.repositories.incident_event_repository import (
    IncidentEventFeed,
    IncidentEventRepository,
    after_statement,
)
from tests.factories import make_event, make_incident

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
    before = datetime.now(UTC)
    now = IncidentEventRepository(session).db_now()

    assert now.tzinfo is not None
    assert abs(now - before) < timedelta(seconds=5)


def test_feed_opens_its_own_session_per_read(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        incident_id = _incident_id(session)
        event = _event(session, incident_id, T0)
        session.commit()
    feed = IncidentEventFeed(session_factory)

    assert [row.id for row in feed.after(T0, lookback_s=1, limit=5, exclude=())] == [event.id]
    assert feed.now().tzinfo is not None
