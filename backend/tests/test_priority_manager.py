import uuid
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.domain.enums import DamageType, ExtractionStatus, IncidentStatus
from app.managers.placement_protocols import PriorityManager
from app.managers.priority_manager import DefaultPriorityManager, PriorityChange
from app.models.incidents import Incident, IncidentEvent
from app.priority.rules import DEFAULT_RULES_PATH, load_rules
from tests.factories import ReportSpec, default_raw_output, seed_incident

RULES = load_rules(DEFAULT_RULES_PATH)
MIN_CONFIDENCE = 0.4
OLD_REASONS = [{"code": "OLD", "label": "Old", "points": 7}]


@pytest.fixture
def manager() -> DefaultPriorityManager:
    return DefaultPriorityManager(RULES, MIN_CONFIDENCE)


def raw(**overrides: Any) -> dict[str, Any]:
    hazards = {
        "road_blocked": False,
        "live_wire": False,
        "structure_hit": False,
        "vehicle_involved": False,
        "water_depth": "none",
        **overrides.pop("hazards", {}),
    }
    return default_raw_output(hazards=hazards, **overrides)


def stored(session: Session, incident_id: uuid.UUID) -> tuple[int | None, list[dict[str, Any]]]:
    session.expire_all()
    incident = session.get(Incident, incident_id)
    assert incident is not None
    return incident.priority, incident.priority_reasons


def test_satisfies_the_protocol(manager: DefaultPriorityManager) -> None:
    protocol: PriorityManager = manager
    assert protocol is manager


def test_open_incident_gets_score_and_reasons(
    session: Session, manager: DefaultPriorityManager
) -> None:
    incident = seed_incident(
        session,
        reports=[
            ReportSpec(extraction_raw_output=raw(severity="medium")),
            ReportSpec(extraction_raw_output=raw(severity="high", hazards={"road_blocked": True})),
        ],
    )

    manager.recalculate(session, [incident.id])

    assert stored(session, incident.id) == (
        53,
        [
            {"code": "ROAD_BLOCKED", "label": "Road is blocked (1 of 2 reports)", "points": 25},
            {"code": "SEVERITY_HIGH", "label": "Rated high severity", "points": 15},
            {"code": "TYPE_FALLEN_TREE", "label": "Fallen tree", "points": 10},
            {"code": "MULTIPLE_REPORTS", "label": "2 reports of this incident", "points": 3},
        ],
    )


def test_merged_and_closed_left_alone(session: Session, manager: DefaultPriorityManager) -> None:
    merged = seed_incident(session, status=IncidentStatus.MERGED, priority=7, reasons=OLD_REASONS)
    closed = seed_incident(session, status=IncidentStatus.CLOSED, priority=7, reasons=OLD_REASONS)

    changes = manager.rescore(session, [merged.id, closed.id])

    assert changes == []
    assert stored(session, merged.id) == (7, OLD_REASONS)
    assert stored(session, closed.id) == (7, OLD_REASONS)


def test_null_priority_gets_a_number(session: Session, manager: DefaultPriorityManager) -> None:
    incident = seed_incident(session, damage_type=DamageType.FLOODING, priority=None)

    (change,) = manager.rescore(session, [incident.id])

    # Flooding 15, road blocked 25, high severity 15 (the default extraction).
    assert change == PriorityChange(incident_id=incident.id, before=None, after=55)
    assert stored(session, incident.id)[0] == 55


def test_failed_only_member_scores_needs_review(
    session: Session, manager: DefaultPriorityManager
) -> None:
    incident = seed_incident(
        session, damage_type=None, reports=[ReportSpec(extraction_status=ExtractionStatus.FAILED)]
    )

    manager.recalculate(session, [incident.id])

    priority, reasons = stored(session, incident.id)
    assert priority == 20
    assert [r["code"] for r in reasons] == ["NEEDS_REVIEW", "SINGLE_REPORT"]


def test_low_confidence_report_needs_review(
    session: Session, manager: DefaultPriorityManager
) -> None:
    deer = raw(confidence=0.1, severity="high", hazards={"live_wire": True})
    incident = seed_incident(
        session, damage_type=None, reports=[ReportSpec(extraction_raw_output=deer)]
    )

    manager.recalculate(session, [incident.id])

    priority, reasons = stored(session, incident.id)
    assert priority == 20
    assert [r["code"] for r in reasons] == ["NEEDS_REVIEW", "LOW_CONFIDENCE", "SINGLE_REPORT"]


def test_unchanged_scores_are_not_written(
    session: Session, manager: DefaultPriorityManager
) -> None:
    incident = seed_incident(session)
    manager.recalculate(session, [incident.id])
    session.commit()
    first = session.scalar(select(Incident.updated_at).where(Incident.id == incident.id))

    changes = manager.rescore(session, [incident.id])
    session.commit()

    assert changes == []
    assert session.scalar(select(Incident.updated_at).where(Incident.id == incident.id)) == first


def test_empty_list_does_nothing(session: Session, manager: DefaultPriorityManager) -> None:
    assert manager.rescore(session, []) == []


def test_duplicate_ids_are_scored_once(session: Session, manager: DefaultPriorityManager) -> None:
    incident = seed_incident(session)

    changes = manager.rescore(session, [incident.id, incident.id])

    assert [c.incident_id for c in changes] == [incident.id]


def test_reasons_only_change_counts(session: Session, manager: DefaultPriorityManager) -> None:
    incident = seed_incident(session)
    manager.recalculate(session, [incident.id])
    priority, _ = stored(session, incident.id)
    session.execute(
        update(Incident).where(Incident.id == incident.id).values(priority_reasons=OLD_REASONS)
    )

    (change,) = manager.rescore(session, [incident.id])

    assert change.before == change.after == priority
    assert stored(session, incident.id)[1] != OLD_REASONS


def test_caller_rollback_undoes_the_write(
    session: Session, manager: DefaultPriorityManager
) -> None:
    incident = seed_incident(session)
    session.commit()

    manager.recalculate(session, [incident.id])
    session.rollback()

    assert stored(session, incident.id)[0] is None


def test_writes_no_events(session: Session, manager: DefaultPriorityManager) -> None:
    incident = seed_incident(session)
    before = session.scalars(select(IncidentEvent.id)).all()

    manager.recalculate(session, [incident.id])

    assert session.scalars(select(IncidentEvent.id)).all() == before


def test_people_in_danger_informational(session: Session, manager: DefaultPriorityManager) -> None:
    calm = seed_incident(session, reports=[ReportSpec(extraction_raw_output=raw(severity="low"))])
    flagged = seed_incident(
        session,
        reports=[ReportSpec(extraction_raw_output=raw(severity="low", people_in_danger=True))],
    )

    manager.recalculate(session, [calm.id, flagged.id])

    calm_priority, _ = stored(session, calm.id)
    flagged_priority, reasons = stored(session, flagged.id)
    assert flagged_priority == calm_priority == 10
    assert reasons[-2] == {
        "code": "PEOPLE_IN_DANGER",
        "label": "Possible emergency — advise 911",
        "points": 0,
    }
