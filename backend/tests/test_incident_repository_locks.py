"""IncidentRepository locks and status changes for the merge engine (contracts R1)."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.domain.enums import IncidentStatus
from app.models.incidents import Incident
from app.repositories.incident_repository import IncidentRepository, LockedIncident
from tests.merge.helpers import add_report, group


def advisory_locks(session: Session) -> int:
    count: int = session.execute(
        text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()")
    ).scalar_one()
    return count


@pytest.mark.parametrize("damage_type", ["fallen_tree", None])
def test_lock_type_holds_one_advisory_lock_until_commit(
    session: Session, damage_type: str | None
) -> None:
    IncidentRepository(session).lock_type(damage_type)
    IncidentRepository(session).lock_type(damage_type)  # re-entrant in one transaction

    assert advisory_locks(session) == 1
    session.commit()
    assert advisory_locks(session) == 0


def test_lock_incidents_sorts_by_id_and_skips_soft_deleted(session: Session) -> None:
    ids = [group(session, [add_report(session).report_id]) for _ in range(3)]
    deleted = group(session, [add_report(session).report_id], deleted_at=datetime.now(UTC))

    rows = IncidentRepository(session).lock_incidents([*reversed(ids), deleted, uuid.uuid4()])

    assert [row.id for row in rows] == sorted(ids)
    assert rows[0] == LockedIncident(
        id=rows[0].id, status=IncidentStatus.OPEN, damage_type="fallen_tree", version=1
    )


def test_bump_versions_adds_one(session: Session) -> None:
    a = group(session, [add_report(session).report_id])
    b = group(session, [add_report(session).report_id])
    repo = IncidentRepository(session)

    repo.bump_versions([a, b])
    repo.bump_versions([a])

    assert {row.id: row.version for row in repo.lock_incidents([a, b])} == {a: 3, b: 2}


def test_set_merged_then_reopen(session: Session) -> None:
    survivor = group(session, [add_report(session).report_id])
    absorbed = group(session, [add_report(session).report_id])
    repo = IncidentRepository(session)

    repo.set_merged(absorbed, survivor)
    session.flush()  # ck_incidents_merged_into holds
    merged = session.execute(
        select(Incident.status, Incident.merged_into_id).where(Incident.id == absorbed)
    ).one()
    repo.reopen(absorbed)
    reopened = session.execute(
        select(Incident.status, Incident.merged_into_id).where(Incident.id == absorbed)
    ).one()

    assert tuple(merged) == ("merged", survivor)
    assert tuple(reopened) == ("open", None)
