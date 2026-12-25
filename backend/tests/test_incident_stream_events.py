"""The live stream picks up Feature 7's actions with no stream change: the hub, on the real
`IncidentEventFeed`, sees each action's new `incident_events` rows and emits
`incident.updated` for every incident they touch."""

import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.domain.enums import ClosedReason, EventKind
from app.managers.incident_action_manager import IncidentActionManager
from app.models.incidents import IncidentEvent
from app.repositories.incident_event_repository import IncidentEventFeed
from app.stream.hub import INCIDENT_UPDATED, StreamHub
from tests.merge.helpers import (
    TOWN,
    Placed,
    incident_row,
    make_manager,
    metres_east,
    place_report,
    unit_vector,
)
from tests.stream_helpers import FAST, FakeStatus, run

# Only explicit poll_once calls read events.
SLOW = replace(FAST, poll_interval_s=60, stats_interval_s=60)
BASE = unit_vector(99)
T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
SAM = "Sam"


def _three(session: Session) -> list[Placed]:
    merge, _ = make_manager()
    placed = [
        place_report(session, merge, at=metres_east(TOWN, m), embedding=BASE, received_at=T0)
        for m in (0, 20, 40)
    ]
    session.commit()
    return placed


def _updated_after(
    session_factory: sessionmaker[Session], action: Callable[[IncidentActionManager], object]
) -> set[uuid.UUID]:
    async def scenario() -> set[uuid.UUID]:
        hub = StreamHub(feed=IncidentEventFeed(session_factory), status=FakeStatus(), settings=SLOW)
        subscriber = await hub.subscribe()
        merge, spy = make_manager()
        with session_factory() as session:
            action(IncidentActionManager(session=session, merge=merge, priority=spy))
        await hub.poll_once()
        updated = set()
        while (message := subscriber.receive_nowait()) is not None:
            if message.event == INCIDENT_UPDATED:
                updated.add(uuid.UUID(message.data["incident_id"]))
        await hub.aclose()
        return updated

    return run(scenario)


def test_a_split_updates_both_incidents(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    placed = _three(session)
    source = placed[0].incident_id
    version = incident_row(session, source).version
    created: list[uuid.UUID] = []

    def split(actions: IncidentActionManager) -> None:
        outcome = actions.split(
            incident_id=source,
            report_ids=[placed[2].report_id],
            expected_version=version,
            actor_name=SAM,
        )
        created.append(outcome.created.id)

    assert _updated_after(session_factory, split) == {source, created[0]}


def test_an_undo_updates_both_incidents(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    placed = _three(session)
    source = placed[0].incident_id
    version = incident_row(session, source).version
    join = session.scalars(
        select(IncidentEvent.id).where(
            IncidentEvent.kind == EventKind.MERGE.value,
            IncidentEvent.evidence["report_id"].astext == str(placed[2].report_id),
        )
    ).one()
    targets: list[uuid.UUID] = []

    def undo(actions: IncidentActionManager) -> None:
        outcome = actions.undo(
            incident_id=source, event_id=join, expected_version=version, actor_name=SAM
        )
        targets.append(outcome.target.id)

    assert _updated_after(session_factory, undo) == {source, targets[0]}


def test_close_and_reopen_update_the_incident(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    placed = _three(session)
    incident_id = placed[0].incident_id
    version = incident_row(session, incident_id).version

    closed = _updated_after(
        session_factory,
        lambda a: a.close(
            incident_id=incident_id,
            expected_version=version,
            reason=ClosedReason.DUPLICATE,
            note=None,
            actor_name=SAM,
        ),
    )
    reopened = _updated_after(
        session_factory,
        lambda a: a.reopen(incident_id=incident_id, expected_version=version + 1, actor_name=SAM),
    )

    assert closed == {incident_id}
    assert reopened == {incident_id}
