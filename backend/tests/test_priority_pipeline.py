"""Ranking through the real merge engine (Feature 6 task 11, edge cases 4-6).

The checkpoint and the D9 case go through `ExtractionManager` with scripted providers and
the worker's own `build_pipeline`; split, absorption and undo drive `SpatialMergeManager`
with the rule-based `DefaultPriorityManager`, as the worker and dispatcher API wire it.
"""

import copy
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import Actor
from app.managers.merge_manager import SpatialMergeManager
from app.managers.priority_manager import DefaultPriorityManager
from app.models.incidents import Incident, IncidentEvent
from app.priority.rules import DEFAULT_RULES_PATH, load_rules
from app.worker.wiring import build_pipeline
from tests.extraction.fakes import VALID_OUTPUT, FakeVisionModel
from tests.extraction.harness import GEMINI, make_harness
from tests.merge.helpers import TOWN, incident_row, metres_east, place_report, unit_vector

SETTINGS = Settings(_env_file=None)
T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
BASE = unit_vector(21)
NO_HAZARDS = {
    "road_blocked": False,
    "live_wire": False,
    "structure_hit": False,
    "vehicle_involved": False,
    "water_depth": "none",
}


def _output(**changes: Any) -> dict[str, Any]:
    output = copy.deepcopy(VALID_OUTPUT)
    output.update(changes)
    return output


def _manager() -> SpatialMergeManager:
    priority = DefaultPriorityManager(
        load_rules(DEFAULT_RULES_PATH), SETTINGS.extraction_min_confidence
    )
    return SpatialMergeManager(SETTINGS, priority)


def _score(session: Session, incident_id: uuid.UUID) -> tuple[int | None, list[str]]:
    session.expire_all()
    incident = incident_row(session, incident_id)
    return incident.priority, [reason["label"] for reason in incident.priority_reasons]


def _open_incidents(session_factory: sessionmaker[Session]) -> list[Incident]:
    with session_factory() as session:
        return list(session.scalars(select(Incident).where(Incident.status == "open")))


def test_second_report_raises_priority(session_factory: sessionmaker[Session]) -> None:
    first = _output(severity="medium", hazards=NO_HAZARDS)
    second = _output(severity="high")  # road blocked
    harness = make_harness(
        session_factory,
        model=FakeVisionModel([first, second], model_name=GEMINI),
        pipeline=build_pipeline(SETTINGS),
    )
    one = harness.add_report(text="Oak down on Maple")
    two = harness.add_report(text="Oak down on Maple")

    harness.process(one)
    (incident,) = _open_incidents(session_factory)
    assert incident.priority == 18
    # D11: one report, so the priority rests on it alone (0 points, the score is unchanged).
    assert incident.priority_reasons == [
        {"code": "TYPE_FALLEN_TREE", "label": "Fallen tree", "points": 10},
        {"code": "SEVERITY_MEDIUM", "label": "Rated medium severity", "points": 8},
        {"code": "SINGLE_REPORT", "label": "Based on 1 report", "points": 0},
    ]

    harness.process(two)
    (merged,) = _open_incidents(session_factory)
    assert merged.id == incident.id
    assert merged.report_count == 2
    assert merged.priority == 53
    assert merged.priority_reasons == [
        {"code": "ROAD_BLOCKED", "label": "Road is blocked (1 of 2 reports)", "points": 25},
        {"code": "SEVERITY_HIGH", "label": "Rated high severity", "points": 15},
        {"code": "TYPE_FALLEN_TREE", "label": "Fallen tree", "points": 10},
        {"code": "MULTIPLE_REPORTS", "label": "2 reports of this incident", "points": 3},
    ]


def test_low_confidence_report_needs_review(session_factory: sessionmaker[Session]) -> None:
    deer = _output(confidence=0.1, hazards={**NO_HAZARDS, "live_wire": True})
    harness = make_harness(
        session_factory,
        model=FakeVisionModel([deer], model_name=GEMINI),
        pipeline=build_pipeline(SETTINGS),
    )

    harness.process(harness.add_report(text="Something in the road"))

    (incident,) = _open_incidents(session_factory)
    assert incident.damage_type is None
    assert incident.priority == 20
    assert [r["code"] for r in incident.priority_reasons] == [
        "NEEDS_REVIEW",
        "LOW_CONFIDENCE",
        "SINGLE_REPORT",
    ]


def test_split_rescores_both_incidents(session: Session) -> None:
    manager = _manager()
    calm = place_report(
        session, manager, embedding=BASE, received_at=T0, severity="medium", hazards=NO_HAZARDS
    )
    blocked = place_report(session, manager, embedding=BASE, received_at=T0)
    assert blocked.incident_id == calm.incident_id
    assert _score(session, calm.incident_id) == (
        53,
        [
            "Road is blocked (1 of 2 reports)",
            "Rated high severity",
            "Fallen tree",
            "2 reports of this incident",
        ],
    )

    result = manager.split(
        session,
        incident_id=calm.incident_id,
        report_ids=[blocked.report_id],
        actor=Actor.DISPATCHER,
    )

    # Same transaction, nothing committed: the old incident drops, the new one rises, and
    # each is left with one report, so each now shows the D11 reason.
    assert _score(session, calm.incident_id) == (
        18,
        ["Fallen tree", "Rated medium severity", "Based on 1 report"],
    )
    assert _score(session, result.created_incident_id) == (
        50,
        ["Road is blocked", "Rated high severity", "Fallen tree", "Based on 1 report"],
    )


def _absorb(session: Session, manager: SpatialMergeManager) -> tuple[uuid.UUID, uuid.UUID]:
    """Incident A (2 reports) absorbs incident B (1 report, 200 m east) when a report
    lands between them (the layout in tests/merge/test_place_absorb.py)."""
    a = place_report(session, manager, at=TOWN, embedding=BASE, received_at=T0)
    place_report(session, manager, at=metres_east(TOWN, -20), embedding=BASE, received_at=T0)
    b = place_report(session, manager, at=metres_east(TOWN, 200), embedding=BASE, received_at=T0)
    assert _score(session, b.incident_id)[0] == 10 + 25 + 15
    place_report(session, manager, at=metres_east(TOWN, 110), embedding=BASE, received_at=T0)
    assert incident_row(session, b.incident_id).status == "merged"
    return a.incident_id, b.incident_id


def test_absorbed_keeps_score(session: Session) -> None:
    survivor_id, absorbed_id = _absorb(session, _manager())

    # Fallen tree 10, road blocked 25, high 15, and 3 extra reports 9.
    assert _score(session, survivor_id)[0] == 59
    # Merged incidents keep their last values, from when B had one report.
    assert _score(session, absorbed_id) == (
        50,
        ["Road is blocked", "Rated high severity", "Fallen tree", "Based on 1 report"],
    )


def test_undo_rescores_reopened(session: Session) -> None:
    manager = _manager()
    survivor_id, absorbed_id = _absorb(session, manager)
    # A stale value on the merged incident shows that the undo really rescored it.
    session.execute(update(Incident).where(Incident.id == absorbed_id).values(priority=1))
    absorb_event = session.scalars(
        select(IncidentEvent).where(
            IncidentEvent.incident_id == survivor_id,
            IncidentEvent.kind == "merge",
            IncidentEvent.evidence["absorbed_incident_id"].astext == str(absorbed_id),
        )
    ).one()

    result = manager.undo(
        session, incident_id=survivor_id, event_id=absorb_event.id, actor=Actor.DISPATCHER
    )

    assert result.restored is True
    assert incident_row(session, absorbed_id).status == "open"
    assert _score(session, absorbed_id)[0] == 50
    assert _score(session, survivor_id)[0] == 10 + 25 + 15 + 6
