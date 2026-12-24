import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.enums import Actor, EventKind, LocationSource
from app.domain.geo import LonLat
from app.models.incidents import Incident, IncidentEvent, IncidentReport
from app.models.reports import Report
from app.repositories.incident_repository import IncidentRepository
from tests.factories import make_report


def _report(session: Session, **overrides: object) -> Report:
    report = make_report(**overrides)
    session.add(report)
    session.flush()
    return report


def test_effective_location_reads_the_view(session: Session) -> None:
    report = _report(
        session,
        location="SRID=4326;POINT(-121.8747 37.6624)",
        location_accuracy_m=12.5,
        location_source=LocationSource.EXIF,
    )

    found = IncidentRepository(session).effective_location(report.id)

    assert found is not None
    assert found.point.lon == pytest.approx(-121.8747)
    assert found.point.lat == pytest.approx(37.6624)
    assert found.accuracy_m == 12.5
    assert found.source is LocationSource.EXIF


def test_no_location_report_has_no_effective_location(session: Session) -> None:
    report = _report(
        session, location=None, location_accuracy_m=None, location_source=LocationSource.NONE
    )

    assert IncidentRepository(session).effective_location(report.id) is None


def test_soft_deleted_report_has_no_effective_location(session: Session) -> None:
    report = _report(session, deleted_at=datetime.now(UTC))

    assert IncidentRepository(session).effective_location(report.id) is None


def test_insert_incident_event_and_link(session: Session) -> None:
    report = _report(session)
    repo = IncidentRepository(session)

    incident_id = repo.insert_incident(
        damage_type="flooding",
        centroid=LonLat(lon=-121.87, lat=37.66),
        radius_m=10.0,
        report_count=1,
    )
    event_id = repo.insert_event(
        incident_id, kind=EventKind.CREATE, actor=Actor.SYSTEM, evidence={"reason": "x"}
    )
    link_id = repo.insert_link(report.id, incident_id, added_by_event_id=event_id)

    incident = session.get(Incident, incident_id)
    assert incident is not None
    assert incident.status == "open"
    assert incident.damage_type == "flooding"
    assert incident.radius_m == 10.0
    assert incident.report_count == 1
    assert incident.version == 1
    assert incident.priority is None
    assert incident.priority_reasons == []
    point = session.execute(
        text(
            "SELECT ST_X(centroid::geometry) AS x, ST_Y(centroid::geometry) AS y "
            "FROM incidents WHERE id = :id"
        ),
        {"id": incident_id},
    ).one()
    assert (point.x, point.y) == pytest.approx((-121.87, 37.66))
    event = session.get(IncidentEvent, event_id)
    assert event is not None
    assert (event.kind, event.actor, event.evidence) == ("create", "system", {"reason": "x"})
    link = session.get(IncidentReport, link_id)
    assert link is not None
    assert (link.report_id, link.incident_id, link.added_by_event_id) == (
        report.id,
        incident_id,
        event_id,
    )


def test_incident_without_location_or_type(session: Session) -> None:
    repo = IncidentRepository(session)

    incident_id = repo.insert_incident(
        damage_type=None, centroid=None, radius_m=None, report_count=1
    )

    incident = session.get(Incident, incident_id)
    assert incident is not None
    assert incident.centroid is None
    assert incident.damage_type is None


def test_empty_incident_is_open_and_blank_until_recalculated(session: Session) -> None:
    incident_id = IncidentRepository(session).insert_empty_incident()

    incident = session.get(Incident, incident_id)
    assert incident is not None
    assert incident.status == "open"
    assert (incident.damage_type, incident.centroid, incident.radius_m) == (None, None, None)
    assert incident.report_count == 0
    assert incident.priority is None


def test_active_link_is_found_and_soft_deleted_one_is_not(session: Session) -> None:
    report = _report(session)
    other = _report(session)
    repo = IncidentRepository(session)
    incident_id = repo.insert_incident(
        damage_type=None, centroid=None, radius_m=None, report_count=1
    )
    event_id = repo.insert_event(incident_id, kind=EventKind.CREATE, actor=Actor.SYSTEM)
    repo.insert_link(report.id, incident_id, added_by_event_id=event_id)
    removed = repo.insert_link(other.id, incident_id, added_by_event_id=event_id)
    link = session.get(IncidentReport, removed)
    assert link is not None
    link.removed_by_event_id = uuid.uuid4()
    link.deleted_at = datetime.now(UTC)
    session.flush()

    assert repo.active_incident_for_report(report.id) == incident_id
    assert repo.active_incident_for_report(other.id) is None


def test_second_active_link_raises_integrity_error(session: Session) -> None:
    report = _report(session)
    repo = IncidentRepository(session)
    incident_id = repo.insert_incident(
        damage_type=None, centroid=None, radius_m=None, report_count=1
    )
    event_id = repo.insert_event(incident_id, kind=EventKind.CREATE, actor=Actor.SYSTEM)
    repo.insert_link(report.id, incident_id, added_by_event_id=event_id)

    with pytest.raises(IntegrityError):
        repo.insert_link(report.id, incident_id, added_by_event_id=event_id)


def test_set_priority_writes_null_and_empty_reasons(session: Session) -> None:
    repo = IncidentRepository(session)
    incident_id = repo.insert_incident(
        damage_type=None, centroid=None, radius_m=None, report_count=1
    )

    repo.set_priority([incident_id], priority=None, reasons=[])

    incident = session.get(Incident, incident_id)
    assert incident is not None
    session.refresh(incident)
    assert incident.priority is None
    assert incident.priority_reasons == []
