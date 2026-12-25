"""`IncidentRepository.set_status` (close and reopen) and `summaries` (the action responses)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import ClosedReason, IncidentStatus
from app.domain.incident_detail import IncidentSummary
from app.models.incidents import Incident
from app.repositories.incident_repository import IncidentRepository
from tests.factories import ReportSpec, seed_incident


def _status(session: Session, incident_id: uuid.UUID) -> tuple[str, str | None]:
    row = session.execute(
        select(Incident.status, Incident.closed_reason).where(Incident.id == incident_id)
    ).one()
    return row.status, row.closed_reason


def test_close_sets_the_reason_and_passes_the_check(session: Session) -> None:
    incident = seed_incident(session)

    IncidentRepository(session).set_status(
        incident.id, IncidentStatus.CLOSED, ClosedReason.NOT_ACTIONABLE
    )
    session.flush()

    assert _status(session, incident.id) == ("closed", "not_actionable")


def test_reopen_clears_the_reason(session: Session) -> None:
    incident = seed_incident(session, status=IncidentStatus.CLOSED, closed_reason="duplicate")

    IncidentRepository(session).set_status(incident.id, IncidentStatus.OPEN, None)
    session.flush()

    assert _status(session, incident.id) == ("open", None)


def test_summaries_in_id_order_without_deleted(session: Session) -> None:
    first = seed_incident(session, priority=40, reports=[ReportSpec(), ReportSpec()])
    second = seed_incident(session, priority=None)
    deleted = seed_incident(session, deleted_at=datetime.now(UTC))
    ids = [first.id, second.id, deleted.id, uuid.uuid4()]

    found = IncidentRepository(session).summaries(ids)

    expected = sorted(
        [
            IncidentSummary(id=first.id, version=1, report_count=2, priority=40),
            IncidentSummary(id=second.id, version=1, report_count=1, priority=None),
        ],
        key=lambda s: s.id,
    )
    assert found == expected
    assert IncidentRepository(session).summaries([]) == []
