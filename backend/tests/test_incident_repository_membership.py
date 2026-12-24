"""IncidentRepository membership writes: links are soft-deleted with an event, never edited
any other way; blocks are stored sorted and never removed."""

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.incidents import IncidentReport, MergeBlock
from app.repositories.incident_repository import IncidentRepository
from tests.merge.helpers import add_report, group


def _links(session: Session, report_id: uuid.UUID) -> list[IncidentReport]:
    session.expire_all()
    return list(
        session.scalars(
            select(IncidentReport)
            .where(IncidentReport.report_id == report_id)
            .order_by(IncidentReport.created_at, IncidentReport.deleted_at.nulls_last())
        )
    )


def test_soft_delete_sets_both_columns_and_returns_the_moved_ids(session: Session) -> None:
    a, b, c = (add_report(session).report_id for _ in range(3))
    incident_id = group(session, [a, b, c])
    event_id = uuid.uuid4()
    before = _links(session, a)[0]
    snapshot = (before.id, before.report_id, before.incident_id, before.added_by_event_id)

    moved = IncidentRepository(session).soft_delete_links(
        incident_id, [a, b, uuid.uuid4()], removed_by_event_id=event_id
    )
    session.flush()  # ck_incident_reports_removed_together holds

    assert sorted(moved) == sorted([a, b])
    [after] = _links(session, a)
    assert after.deleted_at is not None
    assert after.removed_by_event_id == event_id
    assert (after.id, after.report_id, after.incident_id, after.added_by_event_id) == snapshot
    assert IncidentRepository(session).active_report_ids(incident_id) == [c]


def test_soft_delete_on_another_incident_moves_nothing(session: Session) -> None:
    a = add_report(session).report_id
    group(session, [a])

    moved = IncidentRepository(session).soft_delete_links(
        uuid.uuid4(), [a], removed_by_event_id=uuid.uuid4()
    )

    assert moved == []


def test_a_report_can_be_relinked_after_its_link_is_soft_deleted(session: Session) -> None:
    a = add_report(session).report_id
    source = group(session, [a])
    target = group(session, [add_report(session).report_id])
    repo = IncidentRepository(session)
    removed_by, added_by = uuid.uuid4(), uuid.uuid4()

    repo.soft_delete_links(source, [a], removed_by_event_id=removed_by)
    repo.insert_links([a], target, added_by_event_id=added_by)

    assert repo.links_added_by(added_by, target) == [a]
    assert a in repo.active_report_ids(target)
    assert repo.active_report_ids(source) == []
    assert len(_links(session, a)) == 2


def test_a_second_active_link_is_rejected(session: Session) -> None:
    a = add_report(session).report_id
    group(session, [a])
    other = group(session, [add_report(session).report_id])

    with pytest.raises(IntegrityError):
        IncidentRepository(session).insert_links([a], other, added_by_event_id=uuid.uuid4())


def test_links_added_by_returns_active_links_only(session: Session) -> None:
    a, b = add_report(session).report_id, add_report(session).report_id
    incident_id = group(session, [])
    repo = IncidentRepository(session)
    event_id = uuid.uuid4()
    repo.insert_links([a, b], incident_id, added_by_event_id=event_id)
    repo.soft_delete_links(incident_id, [b], removed_by_event_id=uuid.uuid4())

    assert repo.links_added_by(event_id, incident_id) == [a]
    assert repo.links_added_by(event_id, uuid.uuid4()) == []


def test_blocks_are_stored_sorted_and_duplicates_add_nothing(session: Session) -> None:
    low, high = sorted((uuid.uuid4(), uuid.uuid4()))
    other = uuid.uuid4()
    repo = IncidentRepository(session)
    event_id = uuid.uuid4()

    first = repo.insert_blocks([(high, low), (low, other)], event_id)
    again = repo.insert_blocks([(low, high), (high, low)], event_id)
    session.flush()

    assert first == 2
    assert again == 0
    stored = session.execute(
        select(MergeBlock.report_a_id, MergeBlock.report_b_id).where(
            MergeBlock.report_a_id == low, MergeBlock.report_b_id == high
        )
    ).one()
    assert tuple(stored) == (low, high)
    assert session.scalar(select(func.count()).select_from(MergeBlock)) == 2


def test_no_blocks_is_zero(session: Session) -> None:
    assert IncidentRepository(session).insert_blocks([], uuid.uuid4()) == 0


def test_the_repository_cannot_remove_blocks() -> None:
    names = [name for name in dir(IncidentRepository) if "block" in name]
    assert names == ["insert_blocks"]
