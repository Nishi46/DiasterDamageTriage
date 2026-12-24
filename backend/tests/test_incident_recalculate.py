"""Cached incident fields, recalculated from the active members only."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.incidents import Incident
from app.models.reports import Report
from app.repositories.incident_repository import IncidentRepository
from app.repositories.shared_sql import geography_point
from tests.merge.helpers import TOWN, add_report, group, metres_east

MIN_RADIUS = 10.0
MIN_CONFIDENCE = 0.4
T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)


def _recalculate(session: Session, *ids: uuid.UUID) -> None:
    IncidentRepository(session).recalculate_cached(
        list(ids), min_radius_m=MIN_RADIUS, min_confidence=MIN_CONFIDENCE
    )
    session.expire_all()


def _incident(session: Session, incident_id: uuid.UUID) -> Incident:
    incident = session.get(Incident, incident_id)
    assert incident is not None
    return incident


def _distance(session: Session, incident_id: uuid.UUID, point: object) -> float:
    found: float = session.scalar(
        select(func.ST_Distance(Incident.centroid, point)).where(Incident.id == incident_id)
    )
    return found


def test_two_members_40_m_apart(session: Session) -> None:
    east = metres_east(TOWN, 40)
    a = add_report(session, at=TOWN, accuracy_m=5.0)
    b = add_report(session, at=east, accuracy_m=30.0)
    incident_id = group(session, [a.report_id, b.report_id], report_count=0, radius_m=None)

    _recalculate(session, incident_id)

    assert _distance(session, incident_id, geography_point(TOWN)) == pytest.approx(20, abs=1)
    assert _distance(session, incident_id, geography_point(east)) == pytest.approx(20, abs=1)
    incident = _incident(session, incident_id)
    # The circle covers each member plus its accuracy: 20 m + 30 m for the second.
    assert incident.radius_m == pytest.approx(50, abs=1)
    assert incident.report_count == 2


def test_a_single_exact_point_gets_the_minimum_radius(session: Session) -> None:
    a = add_report(session, accuracy_m=None)
    incident_id = group(session, [a.report_id])

    _recalculate(session, incident_id)

    assert _incident(session, incident_id).radius_m == MIN_RADIUS


def test_no_located_members_gives_no_centroid_or_radius(session: Session) -> None:
    a = add_report(session, at=None)
    incident_id = group(session, [a.report_id], centroid="SRID=4326;POINT(-121.87 37.66)")

    _recalculate(session, incident_id)

    incident = _incident(session, incident_id)
    assert incident.centroid is None
    assert incident.radius_m is None
    assert incident.report_count == 1


def test_type_is_the_majority_and_ignores_low_confidence(session: Session) -> None:
    members = [
        add_report(session, damage_type="flooding", received_at=T0),
        add_report(session, damage_type="fallen_tree", received_at=T0 + timedelta(minutes=1)),
        add_report(
            session, damage_type="flooding", confidence=0.1, received_at=T0 + timedelta(minutes=2)
        ),
        add_report(session, extraction=False, received_at=T0 + timedelta(minutes=3)),
    ]
    incident_id = group(session, [m.report_id for m in members], damage_type="road_damage")

    _recalculate(session, incident_id)

    # flooding 1 (one is low confidence), fallen_tree 1: the most recent wins.
    assert _incident(session, incident_id).damage_type == "fallen_tree"


def test_all_unclassified_gives_no_type(session: Session) -> None:
    a = add_report(session, extraction=False)
    incident_id = group(session, [a.report_id])

    _recalculate(session, incident_id)

    assert _incident(session, incident_id).damage_type is None


def test_report_count_counts_active_links_only(session: Session) -> None:
    a, b = add_report(session), add_report(session, at=metres_east(TOWN, 500))
    incident_id = group(session, [a.report_id, b.report_id])
    IncidentRepository(session).soft_delete_links(
        incident_id, [b.report_id], removed_by_event_id=uuid.uuid4()
    )

    _recalculate(session, incident_id)

    incident = _incident(session, incident_id)
    assert incident.report_count == 1
    assert incident.radius_m == pytest.approx(MIN_RADIUS)


def test_report_count_skips_soft_deleted_reports(session: Session) -> None:
    # Matches the priority queries, which count only reports that aren't deleted.
    kept, deleted = add_report(session), add_report(session)
    incident_id = group(session, [kept.report_id, deleted.report_id], report_count=0)
    session.execute(update(Report).where(Report.id == deleted.report_id).values(deleted_at=T0))

    _recalculate(session, incident_id)

    assert _incident(session, incident_id).report_count == 1


def test_merged_incidents_are_left_alone(session: Session) -> None:
    from app.domain.enums import IncidentStatus

    a = add_report(session)
    incident_id = group(
        session, [a.report_id], status=IncidentStatus.MERGED, report_count=7, radius_m=99.0
    )

    _recalculate(session, incident_id)

    incident = _incident(session, incident_id)
    assert (incident.report_count, incident.radius_m) == (7, 99.0)
