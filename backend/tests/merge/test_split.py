"""`split`: a dispatcher moves reports out of an incident into a new one, and the moved
reports are blocked from the ones left behind so they never merge back."""

import uuid
from http import HTTPStatus
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.domain import error_codes
from app.domain.enums import Actor, IncidentStatus
from app.managers.merge_manager import SpatialMergeManager
from app.models.incidents import Incident, MergeBlock
from tests.merge.helpers import (
    Placed,
    count_rows,
    events,
    incident_row,
    incident_versions,
    make_manager,
    place_report,
    unit_vector,
)

BASE = unit_vector(31)


def _three(session: Session, manager: SpatialMergeManager) -> list[Placed]:
    placed = [place_report(session, manager, embedding=BASE) for _ in range(3)]
    assert len({p.incident_id for p in placed}) == 1
    return placed


def test_split_one_of_three(session: Session) -> None:
    manager, spy = make_manager()
    a, b, c = _three(session, manager)
    source_id = a.incident_id
    spy.calls.clear()

    result = manager.split(
        session,
        incident_id=source_id,
        report_ids=[c.report_id],
        actor=Actor.DISPATCHER,
        actor_name="Dana",
        expected_version=3,
    )

    assert result.source_incident_id == source_id
    assert result.merge_blocks_created == 2
    new_id = result.created_incident_id
    source, created = incident_row(session, source_id), incident_row(session, new_id)
    assert (source.report_count, created.report_count) == (2, 1)
    assert source.version == 4
    assert created.version == 1
    assert created.damage_type == "fallen_tree"
    assert created.centroid is not None

    split = events(session, source_id)[-1]
    assert (split.kind, split.actor) == ("split", "dispatcher")
    assert split.evidence["report_ids"] == [str(c.report_id)]
    assert split.evidence["new_incident_id"] == str(new_id)
    assert split.evidence["blocks_written"] == 2
    assert split.evidence["actor_name"] == "Dana"
    assert "thresholds" in split.evidence
    [create] = events(session, new_id)
    assert (create.kind, create.actor) == ("create", "dispatcher")
    assert create.evidence["reason"] == "split"
    assert create.evidence["report_ids"] == [str(c.report_id)]
    assert create.evidence["source_incident_id"] == str(source_id)

    blocks = {
        tuple(row)
        for row in session.execute(select(MergeBlock.report_a_id, MergeBlock.report_b_id))
    }
    assert blocks == {
        tuple(sorted((c.report_id, a.report_id))),
        tuple(sorted((c.report_id, b.report_id))),
    }
    assert [sorted(call) for call in spy.calls] == [sorted([source_id, new_id])]


def test_next_report_does_not_rejoin_split_incidents(session: Session) -> None:
    manager, _ = make_manager()
    a, _, c = _three(session, manager)
    result = manager.split(
        session, incident_id=a.incident_id, report_ids=[c.report_id], actor=Actor.DISPATCHER
    )

    nearby = place_report(session, manager, embedding=BASE)

    assert nearby.incident_id in {a.incident_id, result.created_incident_id}
    assert incident_row(session, a.incident_id).status == "open"
    assert incident_row(session, result.created_incident_id).status == "open"


def test_listing_a_report_twice_moves_it_once(session: Session) -> None:
    manager, _ = make_manager()
    a, _, c = _three(session, manager)

    result = manager.split(
        session,
        incident_id=a.incident_id,
        report_ids=[c.report_id, c.report_id],
        actor=Actor.DISPATCHER,
    )

    assert incident_row(session, result.created_incident_id).report_count == 1


def _fails(
    session: Session,
    manager: SpatialMergeManager,
    code: str,
    status: HTTPStatus,
    **kwargs: Any,
) -> ApiError:
    before = count_rows(session)
    versions = incident_versions(session)
    with pytest.raises(ApiError) as caught:
        manager.split(session, actor=Actor.DISPATCHER, **kwargs)
    assert (caught.value.code, caught.value.status) == (code, status)
    assert count_rows(session) == before
    session.expire_all()
    assert incident_versions(session) == versions
    return caught.value


def test_unknown_incident(session: Session) -> None:
    manager, _ = make_manager()
    a, *_ = _three(session, manager)

    _fails(
        session,
        manager,
        error_codes.INCIDENT_NOT_FOUND,
        HTTPStatus.NOT_FOUND,
        incident_id=uuid.uuid4(),
        report_ids=[a.report_id],
    )


def test_soft_deleted_incident_is_not_found(session: Session) -> None:
    manager, _ = make_manager()
    a, *_ = _three(session, manager)
    session.execute(
        update(Incident).where(Incident.id == a.incident_id).values(deleted_at=Incident.created_at)
    )

    _fails(
        session,
        manager,
        error_codes.INCIDENT_NOT_FOUND,
        HTTPStatus.NOT_FOUND,
        incident_id=a.incident_id,
        report_ids=[a.report_id],
    )


def test_a_report_not_in_the_incident(session: Session) -> None:
    manager, _ = make_manager()
    a, *_ = _three(session, manager)
    other = place_report(session, manager, damage_type="flooding")

    _fails(
        session,
        manager,
        error_codes.REPORT_NOT_IN_INCIDENT,
        HTTPStatus.BAD_REQUEST,
        incident_id=a.incident_id,
        report_ids=[a.report_id, other.report_id],
    )


def test_split_all_is_rejected(session: Session) -> None:
    manager, _ = make_manager()
    placed = _three(session, manager)

    _fails(
        session,
        manager,
        error_codes.SPLIT_WOULD_EMPTY_INCIDENT,
        HTTPStatus.BAD_REQUEST,
        incident_id=placed[0].incident_id,
        report_ids=[p.report_id for p in placed],
    )


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (IncidentStatus.CLOSED, error_codes.INCIDENT_CLOSED),
        (IncidentStatus.MERGED, error_codes.INCIDENT_NOT_OPEN),
    ],
)
def test_only_open_incidents_split(session: Session, status: IncidentStatus, code: str) -> None:
    manager, _ = make_manager()
    a, b, _ = _three(session, manager)
    other = place_report(session, manager, damage_type="flooding")
    merged_into = other.incident_id if status is IncidentStatus.MERGED else None
    closed_reason = "resolved" if status is IncidentStatus.CLOSED else None
    session.execute(
        update(Incident)
        .where(Incident.id == a.incident_id)
        .values(status=status, merged_into_id=merged_into, closed_reason=closed_reason)
    )

    _fails(
        session,
        manager,
        code,
        HTTPStatus.CONFLICT,
        incident_id=a.incident_id,
        report_ids=[b.report_id],
    )


def test_stale_expected_version(session: Session) -> None:
    manager, _ = make_manager()
    a, b, _ = _three(session, manager)

    error = _fails(
        session,
        manager,
        error_codes.VERSION_CONFLICT,
        HTTPStatus.CONFLICT,
        incident_id=a.incident_id,
        report_ids=[b.report_id],
        expected_version=2,
    )

    assert [detail.message for detail in error.details] == ["current is 3"]
