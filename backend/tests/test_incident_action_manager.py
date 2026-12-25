"""`IncidentActionManager.split` and `.undo`: the dispatcher's actions, committed or not at all."""

import uuid
from datetime import UTC, datetime
from http import HTTPStatus

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import ApiError
from app.domain import error_codes
from app.domain.enums import Actor, EventKind
from app.managers.incident_action_manager import IncidentActionManager
from app.managers.merge_manager import SpatialMergeManager
from app.models.incidents import Incident, IncidentEvent
from tests.merge.helpers import (
    TOWN,
    Placed,
    SpyPriority,
    count_rows,
    incident_row,
    make_manager,
    metres_east,
    place_report,
    unit_vector,
)

T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
BASE = unit_vector(23)
SAM = "Sam"


def _actions(session: Session) -> tuple[IncidentActionManager, SpatialMergeManager, SpyPriority]:
    merge, spy = make_manager()
    return IncidentActionManager(session=session, merge=merge, priority=spy), merge, spy


def _place(session: Session, merge: SpatialMergeManager, metres: float) -> Placed:
    placed = place_report(
        session, merge, at=metres_east(TOWN, metres), embedding=BASE, received_at=T0
    )
    session.commit()
    return placed


def _three(session: Session, merge: SpatialMergeManager) -> list[Placed]:
    placed = [_place(session, merge, m) for m in (0, 20, 40)]
    assert len({p.incident_id for p in placed}) == 1
    return placed


def _version(session: Session, incident_id: uuid.UUID) -> int:
    session.expire_all()
    return incident_row(session, incident_id).version


def test_split_commits_and_returns_both_sides(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    actions, merge, _ = _actions(session)
    placed = _three(session, merge)
    source = placed[0].incident_id
    before = _version(session, source)

    result = actions.split(
        incident_id=source,
        report_ids=[placed[2].report_id],
        expected_version=before,
        actor_name=SAM,
    )

    assert result.source.id == source
    assert result.source.version == before + 1
    assert result.source.report_count == 2
    assert result.created.version == 1
    assert result.created.report_count == 1
    assert result.merge_blocks_created == 2
    with session_factory() as other:
        assert other.get(Incident, result.created.id) is not None
        split = other.scalars(
            select(IncidentEvent).where(IncidentEvent.kind == EventKind.SPLIT.value)
        ).one()
    assert split.actor == Actor.DISPATCHER.value
    assert split.evidence["actor_name"] == SAM


def test_undo_of_a_join(session: Session) -> None:
    actions, merge, _ = _actions(session)
    first = _place(session, merge, 0)
    second = _place(session, merge, 20)
    join = session.scalars(
        select(IncidentEvent).where(IncidentEvent.kind == EventKind.MERGE.value)
    ).one()

    result = actions.undo(
        incident_id=first.incident_id,
        event_id=join.id,
        expected_version=_version(session, first.incident_id),
        actor_name=SAM,
    )

    assert result.restored is False
    assert result.report_ids_moved == (second.report_id,)
    assert result.report_ids_skipped == ()
    assert result.target.version == 1
    assert result.target.report_count == 1
    assert result.source.report_count == 1
    undo = session.scalars(
        select(IncidentEvent).where(
            IncidentEvent.kind == EventKind.UNDO.value,
            IncidentEvent.incident_id == first.incident_id,
        )
    ).one()
    assert undo.actor == Actor.DISPATCHER.value
    assert undo.evidence["actor_name"] == SAM


def test_undo_absorb_bumps_both_versions(session: Session) -> None:
    actions, merge, _ = _actions(session)
    _place(session, merge, 0)
    _place(session, merge, -20)
    absorbed = _place(session, merge, 200)
    bridge = _place(session, merge, 110)
    survivor = bridge.incident_id
    absorbed_version = _version(session, absorbed.incident_id)
    absorb = session.scalars(
        select(IncidentEvent).where(
            IncidentEvent.incident_id == survivor,
            IncidentEvent.kind == EventKind.MERGE.value,
            IncidentEvent.evidence["absorbed_incident_id"].astext == str(absorbed.incident_id),
        )
    ).one()

    result = actions.undo(
        incident_id=survivor,
        event_id=absorb.id,
        expected_version=_version(session, survivor),
        actor_name=SAM,
    )

    assert result.restored is True
    assert result.target.id == absorbed.incident_id
    assert result.target.version == absorbed_version + 1
    assert incident_row(session, absorbed.incident_id).status == "open"


def test_stale_version_is_409_and_writes_nothing(session: Session) -> None:
    actions, merge, _ = _actions(session)
    placed = _three(session, merge)
    source = placed[0].incident_id
    before = count_rows(session)

    with pytest.raises(ApiError) as raised:
        actions.split(
            incident_id=source,
            report_ids=[placed[2].report_id],
            expected_version=_version(session, source) - 1,
            actor_name=SAM,
        )

    assert raised.value.code == error_codes.VERSION_CONFLICT
    assert raised.value.status == HTTPStatus.CONFLICT
    session.expire_all()
    assert count_rows(session) == before


def test_a_400_from_the_merge_manager_rolls_back(session: Session) -> None:
    actions, merge, _ = _actions(session)
    placed = _three(session, merge)
    source = placed[0].incident_id
    before = count_rows(session)

    with pytest.raises(ApiError) as raised:
        actions.split(
            incident_id=source,
            report_ids=[p.report_id for p in placed],
            expected_version=_version(session, source),
            actor_name=SAM,
        )

    assert raised.value.code == error_codes.SPLIT_WOULD_EMPTY_INCIDENT
    session.expire_all()
    assert count_rows(session) == before
    # The session is usable after the rollback.
    assert _version(session, source) >= 1
