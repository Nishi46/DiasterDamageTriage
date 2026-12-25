"""`IncidentActionManager.close` and `.reopen`: the row lock only (R1 step 2), the version
before the status, a `status_change` event and a version bump."""

import threading
import uuid
from datetime import UTC, datetime
from http import HTTPStatus

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import ApiError
from app.domain import error_codes
from app.domain.enums import Actor, ClosedReason, EventKind, IncidentStatus
from app.managers.incident_action_manager import IncidentActionManager
from app.models.incidents import IncidentEvent
from app.repositories.incident_repository import IncidentRepository
from tests.factories import seed_incident
from tests.merge.helpers import (
    TOWN,
    SpyPriority,
    count_rows,
    incident_row,
    make_manager,
    metres_east,
    place_report,
    unit_vector,
)

SAM = "Sam"
T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)


def _actions(session: Session) -> tuple[IncidentActionManager, SpyPriority]:
    merge, spy = make_manager()
    return IncidentActionManager(session=session, merge=merge, priority=spy), spy


def _status_events(session: Session, incident_id: uuid.UUID) -> list[IncidentEvent]:
    return list(
        session.scalars(
            select(IncidentEvent)
            .where(
                IncidentEvent.incident_id == incident_id,
                IncidentEvent.kind == EventKind.STATUS_CHANGE.value,
            )
            .order_by(IncidentEvent.created_at, IncidentEvent.id)
        )
    )


def _fails(code: str, call: object) -> ApiError:
    assert callable(call)
    with pytest.raises(ApiError) as raised:
        call()
    assert raised.value.code == code
    assert raised.value.status == HTTPStatus.CONFLICT
    return raised.value


def test_open_closed_open(session: Session, session_factory: sessionmaker[Session]) -> None:
    incident = seed_incident(session)
    session.commit()
    actions, spy = _actions(session)

    closed = actions.close(
        incident_id=incident.id,
        expected_version=1,
        reason=ClosedReason.RESOLVED,
        note="Crew cleared it",
        actor_name=SAM,
    )

    assert (closed.status, closed.closed_reason, closed.version) == (
        IncidentStatus.CLOSED,
        ClosedReason.RESOLVED,
        2,
    )
    assert spy.calls == []
    with session_factory() as other:
        assert incident_row(other, incident.id).closed_reason == "resolved"

    reopened = actions.reopen(incident_id=incident.id, expected_version=2, actor_name=SAM)

    assert (reopened.status, reopened.closed_reason, reopened.version) == (
        IncidentStatus.OPEN,
        None,
        3,
    )
    assert spy.calls == [[incident.id]]
    session.expire_all()
    row = incident_row(session, incident.id)
    assert (row.status, row.closed_reason, row.version) == ("open", None, 3)
    events = _status_events(session, incident.id)
    assert [e.evidence for e in events] == [
        {
            "from": "open",
            "to": "closed",
            "reason": "resolved",
            "note": "Crew cleared it",
            "actor_name": SAM,
        },
        {"from": "closed", "to": "open", "reason": None, "note": None, "actor_name": SAM},
    ]
    assert {e.actor for e in events} == {Actor.DISPATCHER.value}


def test_closing_a_closed_incident(session: Session) -> None:
    incident = seed_incident(session, status=IncidentStatus.CLOSED)
    session.commit()
    actions, _ = _actions(session)

    _fails(
        error_codes.INVALID_STATUS_TRANSITION,
        lambda: actions.close(
            incident_id=incident.id,
            expected_version=1,
            reason=ClosedReason.DUPLICATE,
            note=None,
            actor_name=SAM,
        ),
    )


def test_reopening_an_open_incident(session: Session) -> None:
    incident = seed_incident(session)
    session.commit()
    actions, _ = _actions(session)

    _fails(
        error_codes.INVALID_STATUS_TRANSITION,
        lambda: actions.reopen(incident_id=incident.id, expected_version=1, actor_name=SAM),
    )


@pytest.mark.parametrize("action", ["close", "reopen"])
def test_either_on_a_merged_incident(session: Session, action: str) -> None:
    survivor = seed_incident(session)
    merged = seed_incident(session, status=IncidentStatus.MERGED, merged_into_id=survivor.id)
    session.commit()
    actions, spy = _actions(session)
    before = count_rows(session)

    def call() -> object:
        if action == "close":
            return actions.close(
                incident_id=merged.id,
                expected_version=1,
                reason=ClosedReason.INVALID,
                note=None,
                actor_name=SAM,
            )
        return actions.reopen(incident_id=merged.id, expected_version=1, actor_name=SAM)

    _fails(error_codes.INVALID_STATUS_TRANSITION, call)
    session.expire_all()
    assert count_rows(session) == before
    assert spy.calls == []


def test_stale_version_wins_over_a_wrong_status(session: Session) -> None:
    incident = seed_incident(session, status=IncidentStatus.CLOSED)
    session.commit()
    actions, _ = _actions(session)

    error = _fails(
        error_codes.VERSION_CONFLICT,
        lambda: actions.close(
            incident_id=incident.id,
            expected_version=7,
            reason=ClosedReason.RESOLVED,
            note=None,
            actor_name=SAM,
        ),
    )

    assert [d.message for d in error.details] == ["current is 1"]
    assert [d.field for d in error.details] == ["expected_version"]


def test_unknown_incident_is_404(session: Session) -> None:
    actions, _ = _actions(session)

    with pytest.raises(ApiError) as raised:
        actions.reopen(incident_id=uuid.uuid4(), expected_version=1, actor_name=SAM)

    assert raised.value.code == error_codes.INCIDENT_NOT_FOUND
    assert raised.value.status == HTTPStatus.NOT_FOUND


def test_close_takes_no_advisory_lock(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    """R1 step 2 only. A repository spy pauses inside close, after the row lock, while a
    second connection reads `pg_locks`."""
    incident = seed_incident(session)
    session.commit()
    paused, resume = threading.Event(), threading.Event()
    seen: list[int] = []

    class PausingRepository(IncidentRepository):
        def set_status(self, *args: object, **kwargs: object) -> None:
            super().set_status(*args, **kwargs)  # type: ignore[arg-type]
            paused.set()
            resume.wait(timeout=10)

    merge, spy = make_manager()
    actions = IncidentActionManager(
        session=session, merge=merge, priority=spy, writes=PausingRepository
    )

    def watch() -> None:
        paused.wait(timeout=10)
        with session_factory() as other:
            seen.append(
                other.scalar(text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'")) or 0
            )
        resume.set()

    watcher = threading.Thread(target=watch)
    watcher.start()
    actions.close(
        incident_id=incident.id,
        expected_version=1,
        reason=ClosedReason.RESOLVED,
        note=None,
        actor_name=SAM,
    )
    watcher.join(timeout=10)

    assert seen == [0]


def test_after_close_a_nearby_report_makes_a_new_incident(session: Session) -> None:
    merge, spy = make_manager()
    base = unit_vector(5)
    first = place_report(session, merge, at=TOWN, embedding=base, received_at=T0)
    session.commit()
    actions = IncidentActionManager(session=session, merge=merge, priority=spy)
    actions.close(
        incident_id=first.incident_id,
        expected_version=incident_row(session, first.incident_id).version,
        reason=ClosedReason.RESOLVED,
        note=None,
        actor_name=SAM,
    )

    nearby = place_report(session, merge, at=metres_east(TOWN, 10), embedding=base, received_at=T0)

    assert nearby.incident_id != first.incident_id
