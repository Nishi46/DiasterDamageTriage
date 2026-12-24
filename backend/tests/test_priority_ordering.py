"""The list query's priority order and the eval hook's `rank` must agree (edge cases 2, 9)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.domain.incidents import DefaultPriorityScale, IncidentFilter, IncidentSort
from app.managers.incident_query_manager import IncidentQueryManager
from app.priority.ranking import rank
from app.repositories.incident_read_repository import IncidentReadRepository
from app.repositories.priority_repository import PriorityRepository
from tests.factories import ReportSpec, seed_incident

T0 = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
LIMIT = 50


def test_sql_order_matches_rank(session: Session) -> None:
    def at(minutes: int) -> ReportSpec:
        return ReportSpec(received_at=T0 + timedelta(minutes=minutes))

    incidents = [
        seed_incident(session, priority=100, reports=[at(30)]),
        seed_incident(session, priority=100, reports=[at(10), at(40)]),
        seed_incident(session, priority=100, reports=[at(10)]),  # tie on time: id decides
        seed_incident(session, priority=55, reports=[at(0)]),
        seed_incident(session, priority=55, reports=[at(-5), at(50)]),
        seed_incident(session, priority=55, reports=[at(5)]),
        seed_incident(session, priority=20, reports=[]),
        seed_incident(session, priority=None, reports=[at(-60)]),
        seed_incident(session, priority=None, reports=[at(-30)]),
    ]
    session.flush()
    manager = IncidentQueryManager(
        repository=IncidentReadRepository(session),
        priority_scale=DefaultPriorityScale(),
        map_cap=LIMIT,
    )

    listed = [
        item.row.id for item in manager.list(IncidentFilter(), IncidentSort(), 0, LIMIT).items
    ]
    ranked = rank(PriorityRepository(session).rank_keys([i.id for i in incidents]))

    assert listed == ranked
    assert len(ranked) == len(incidents)
