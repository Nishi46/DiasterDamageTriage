from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import EventKind, ExtractionStatus, IncidentStatus, LocationSource
from app.models.incidents import IncidentEvent, IncidentReport
from app.models.reports import Report, ReportExtraction
from tests.factories import ReportSpec, seed_incident

RECEIVED = datetime(2026, 12, 22, 14, 0, tzinfo=UTC)


def test_seed_incident_builds_a_consistent_incident(session: Session) -> None:
    incident = seed_incident(
        session,
        priority=82,
        reasons=[{"code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 30}],
        reports=[ReportSpec(received_at=RECEIVED), ReportSpec()],
    )
    session.commit()

    events = session.scalars(
        select(IncidentEvent).where(IncidentEvent.incident_id == incident.id)
    ).all()
    links = session.scalars(
        select(IncidentReport).where(IncidentReport.incident_id == incident.id)
    ).all()
    report_ids = [link.report_id for link in links]
    reports = session.scalars(select(Report).where(Report.id.in_(report_ids))).all()
    extractions = session.scalars(
        select(ReportExtraction).where(ReportExtraction.report_id.in_(report_ids))
    ).all()

    assert incident.status == IncidentStatus.OPEN
    assert incident.priority == 82
    assert incident.report_count == 2
    assert [event.kind for event in events] == [EventKind.CREATE]
    assert {link.added_by_event_id for link in links} == {events[0].id}
    assert all(link.deleted_at is None for link in links)
    assert len(reports) == 2
    assert RECEIVED in {report.received_at for report in reports}
    assert len(extractions) == 2
    assert all(e.raw_output and "summary" in e.raw_output for e in extractions)


def test_inactive_report_gets_a_soft_deleted_link(session: Session) -> None:
    incident = seed_incident(session, reports=[ReportSpec(), ReportSpec(active=False)])
    session.commit()

    links = session.scalars(
        select(IncidentReport).where(IncidentReport.incident_id == incident.id)
    ).all()

    assert incident.report_count == 1
    assert sorted(link.deleted_at is None for link in links) == [False, True]
    removed = next(link for link in links if link.deleted_at is not None)
    assert removed.removed_by_event_id is not None


def test_report_without_location_and_failed_extraction(session: Session) -> None:
    incident = seed_incident(
        session,
        centroid=None,
        reports=[
            ReportSpec(
                location=None,
                accuracy_m=None,
                source=LocationSource.NONE,
                extraction_status=ExtractionStatus.FAILED,
            )
        ],
    )
    session.commit()

    link = session.scalars(
        select(IncidentReport).where(IncidentReport.incident_id == incident.id)
    ).one()
    report = session.get_one(Report, link.report_id)
    extraction = session.scalars(
        select(ReportExtraction).where(ReportExtraction.report_id == report.id)
    ).one()

    assert incident.centroid is None
    assert report.location is None
    assert report.location_source == LocationSource.NONE
    assert extraction.status == ExtractionStatus.FAILED
    assert extraction.raw_output is None


def test_merged_status_gets_a_merge_target(session: Session) -> None:
    incident = seed_incident(session, status=IncidentStatus.MERGED)
    session.commit()

    assert incident.merged_into_id is not None
