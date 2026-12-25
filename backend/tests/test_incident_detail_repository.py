"""`IncidentDetailRepository` against real Postgres: which reports, extractions, jobs and
events the detail page reads."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.domain.enums import (
    Actor,
    DamageType,
    EventKind,
    ExtractionStatus,
    IncidentStatus,
    JobStatus,
    LocationSource,
)
from app.domain.incident_detail import ActiveLink, ChainStep
from app.domain.incidents import LatLon
from app.models.incidents import Incident, IncidentEvent, IncidentReport
from app.models.queue_jobs import QueueJob
from app.models.reports import Report
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.repositories.incident_detail_repository import IncidentDetailRepository
from tests.factories import (
    ReportSpec,
    default_raw_output,
    make_event,
    make_extraction,
    seed_incident,
)
from tests.merge.helpers import (
    TOWN,
    Placed,
    make_manager,
    metres_east,
    place_report,
    unit_vector,
)

# Before any clock-stamped seed row, so ordering by received_at is fixed.
T0 = datetime(2026, 1, 1, 14, 0, tzinfo=UTC)


@pytest.fixture
def repo(session: Session) -> IncidentDetailRepository:
    return IncidentDetailRepository(session)


def _report_ids(session: Session, incident: Incident) -> list[uuid.UUID]:
    """In the order `seed_incident` made them (its `received_at` defaults to the clock)."""
    return list(
        session.scalars(
            select(IncidentReport.report_id)
            .join(Report, Report.id == IncidentReport.report_id)
            .where(IncidentReport.incident_id == incident.id)
            .order_by(Report.received_at, Report.id)
        )
    )


# incident and chain_step


def test_incident_reads_the_header(session: Session, repo: IncidentDetailRepository) -> None:
    incident = seed_incident(
        session,
        priority=82,
        reasons=[{"code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 30}],
        status=IncidentStatus.CLOSED,
        closed_reason="duplicate",
    )

    header = repo.incident(incident.id)

    assert header is not None
    assert header.id == incident.id
    assert header.status is IncidentStatus.CLOSED
    assert header.closed_reason == "duplicate"
    assert header.version == 1
    assert header.damage_type is DamageType.FALLEN_TREE
    assert header.priority == 82
    assert [r.code for r in header.priority_reasons] == ["ROAD_BLOCKED"]
    assert header.centroid == LatLon(lat=37.6624, lon=-121.8747)
    assert header.radius_m == 25.0
    assert header.merged_into_id is None


def test_soft_deleted_or_missing_incident_is_none(
    session: Session, repo: IncidentDetailRepository
) -> None:
    deleted = seed_incident(session, deleted_at=T0)

    assert repo.incident(deleted.id) is None
    assert repo.incident(uuid.uuid4()) is None
    assert repo.chain_step(deleted.id) is None


def test_chain_step_reads_status_and_target(
    session: Session, repo: IncidentDetailRepository
) -> None:
    survivor = seed_incident(session)
    merged = seed_incident(session, status=IncidentStatus.MERGED, merged_into_id=survivor.id)

    assert repo.chain_step(merged.id) == ChainStep(IncidentStatus.MERGED, survivor.id)
    assert repo.chain_step(survivor.id) == ChainStep(IncidentStatus.OPEN, None)


# reports


def test_inactive_links_and_deleted_reports_are_left_out(
    session: Session, repo: IncidentDetailRepository
) -> None:
    incident = seed_incident(
        session,
        reports=[ReportSpec(received_at=T0), ReportSpec(active=False), ReportSpec()],
    )
    first, _, third = _report_ids(session, incident)
    session.execute(update(Report).where(Report.id == third).values(deleted_at=T0))

    assert [r.id for r in repo.reports(incident.id)] == [first]
    # The merge manager counts every active link, a deleted report's included.
    assert {link.report_id for link in repo.links(incident.id)} == {first, third}


def test_reports_are_oldest_first_by_received_at(
    session: Session, repo: IncidentDetailRepository
) -> None:
    incident = seed_incident(session, reports=[ReportSpec(received_at=T0), ReportSpec()])
    earlier, later = _report_ids(session, incident)
    # created_at says the other way round; received_at wins (contracts R3).
    session.execute(
        update(Report).where(Report.id == later).values(created_at=T0 - timedelta(days=1))
    )

    assert [r.id for r in repo.reports(incident.id)] == [earlier, later]


def test_location_comes_from_the_view(session: Session, repo: IncidentDetailRepository) -> None:
    incident = seed_incident(
        session,
        reports=[
            ReportSpec(accuracy_m=12.0, source=LocationSource.EXIF),
            ReportSpec(location=None, accuracy_m=None, source=LocationSource.NONE),
        ],
    )
    located, nowhere = _report_ids(session, incident)

    rows = {r.id: r for r in repo.reports(incident.id)}

    assert rows[located].location == LatLon(lat=37.6624, lon=-121.8747)
    assert rows[located].location_accuracy_m == 12.0
    assert rows[located].location_source is LocationSource.EXIF
    assert rows[nowhere].location is None
    assert rows[nowhere].location_source is LocationSource.NONE


def test_report_fields(session: Session, repo: IncidentDetailRepository) -> None:
    incident = seed_incident(session)
    (report_id,) = _report_ids(session, incident)
    session.execute(update(Report).where(Report.id == report_id).values(photo_key="r/p.jpg"))

    (row,) = repo.reports(incident.id)

    assert row.text == "Tree down across Maple St"
    assert row.has_photo is True
    assert row.added_by_event_id is not None
    assert row.extraction is not None
    assert row.extraction.model == "gemini-2.5-flash"
    assert row.extraction.damage_type is DamageType.FALLEN_TREE
    assert row.extraction.summary == default_raw_output()["summary"]
    assert row.extraction.hazards == {"road_blocked": True}
    assert row.extraction.confidence == 0.9
    assert row.extraction.people_in_danger is False


def test_older_succeeded_beats_newer_failed(
    session: Session, repo: IncidentDetailRepository
) -> None:
    incident = seed_incident(session, reports=[ReportSpec(extraction_created_at=T0)])
    (report_id,) = _report_ids(session, incident)
    session.add(
        make_extraction(
            report_id,
            status=ExtractionStatus.FAILED,
            created_at=T0 + timedelta(minutes=1),
            damage_type=None,
            severity=None,
            embedding=None,
            embedding_model=None,
            error="MODEL_ERROR",
        )
    )
    session.flush()

    (row,) = repo.reports(incident.id)

    assert row.extraction is not None
    assert row.extraction.damage_type is DamageType.FALLEN_TREE


def test_no_extraction_and_the_job_status(session: Session, repo: IncidentDetailRepository) -> None:
    incident = seed_incident(
        session, reports=[ReportSpec(extraction_status=None), ReportSpec(extraction_status=None)]
    )
    with_job, without_job = _report_ids(session, incident)
    session.add(
        QueueJob(
            topic=EXTRACT_REPORT_TOPIC,
            payload={"report_id": str(with_job)},
            dedupe_key=str(with_job),
            status=JobStatus.FAILED,
            max_attempts=3,
        )
    )
    session.flush()

    rows = {r.id: r for r in repo.reports(incident.id)}

    assert rows[with_job].extraction is None
    assert rows[with_job].job_status is JobStatus.FAILED
    assert rows[without_job].job_status is None


# events


def test_events_newest_first_then_id(session: Session, repo: IncidentDetailRepository) -> None:
    incident = seed_incident(session, reports=[])
    # After the seeded create event, whose created_at is now().
    later = datetime.now(UTC) + timedelta(days=1)
    low, high = sorted((uuid.uuid4(), uuid.uuid4()))
    for event_id, minutes in ((low, 5), (high, 5)):
        session.add(
            make_event(incident.id, id=event_id, created_at=later + timedelta(minutes=minutes))
        )
    session.add(
        make_event(
            incident.id,
            kind=EventKind.STATUS_CHANGE,
            actor=Actor.DISPATCHER,
            created_at=later + timedelta(minutes=9),
            evidence={"actor_name": "Sam"},
        )
    )
    session.flush()

    found = repo.events(incident.id)

    assert [e.kind for e in found[:1]] == [EventKind.STATUS_CHANGE]
    assert found[0].actor is Actor.DISPATCHER
    assert found[0].evidence == {"actor_name": "Sam"}
    assert [e.id for e in found[1:3]] == [high, low]


def test_undone_by_event_id_after_undo(session: Session, repo: IncidentDetailRepository) -> None:
    manager, _ = make_manager()
    base = unit_vector(7)
    first = place_report(session, manager, at=TOWN, embedding=base, received_at=T0)
    second = place_report(
        session, manager, at=metres_east(TOWN, 10), embedding=base, received_at=T0
    )
    assert second.incident_id == first.incident_id
    join = session.scalars(
        select(IncidentEvent).where(IncidentEvent.kind == EventKind.MERGE.value)
    ).one()

    undo = manager.undo(
        session, incident_id=first.incident_id, event_id=join.id, actor=Actor.DISPATCHER
    )

    events = {e.id: e for e in repo.events(first.incident_id)}
    undo_event = next(e for e in events.values() if e.kind is EventKind.UNDO)
    assert events[join.id].undone_by_event_id == undo_event.id
    assert undo_event.reverses_event_id == join.id
    assert undo_event.undone_by_event_id is None
    assert undo.target_incident_id != first.incident_id
    assert repo.links(first.incident_id) == [
        ActiveLink(report_id=first.report_id, added_by_event_id=_create_id(session, first))
    ]


def _create_id(session: Session, placed: Placed) -> uuid.UUID:
    found: uuid.UUID = session.scalars(
        select(IncidentReport.added_by_event_id).where(
            IncidentReport.report_id == placed.report_id, IncidentReport.deleted_at.is_(None)
        )
    ).one()
    return found


def test_submitted_times(session: Session, repo: IncidentDetailRepository) -> None:
    incident = seed_incident(session, reports=[ReportSpec(), ReportSpec()])
    kept, deleted = _report_ids(session, incident)
    session.execute(update(Report).where(Report.id == deleted).values(deleted_at=T0))
    sent = session.scalar(select(Report.submitted_at).where(Report.id == kept))

    assert repo.submitted_times([kept, deleted, uuid.uuid4()]) == {kept: sent}
    assert repo.submitted_times([]) == {}
