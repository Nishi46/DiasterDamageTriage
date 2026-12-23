import copy
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.enums import EventKind, LocationSource
from app.domain.extraction_records import NewSucceededExtraction
from app.extraction.schema import ExtractionOutput
from app.managers.incident_pipeline import (
    DefaultIncidentPipeline,
    NoopPriorityManager,
    StandaloneMergeManager,
)
from app.models.incidents import Incident, IncidentEvent, IncidentReport
from app.models.reports import Report
from app.repositories.extraction_repository import ExtractionRepository
from tests.extraction.fakes import VALID_OUTPUT, deterministic_vector
from tests.factories import make_report


def _pipeline() -> DefaultIncidentPipeline:
    return DefaultIncidentPipeline(StandaloneMergeManager(), NoopPriorityManager())


def _report(session: Session, **overrides: object) -> Report:
    report = make_report(**overrides)
    session.add(report)
    session.flush()
    return report


def _extraction(session: Session, report_id: uuid.UUID, **output_changes: object) -> uuid.UUID:
    output = copy.deepcopy(VALID_OUTPUT)
    output.update(output_changes)
    return ExtractionRepository(session).insert_succeeded(
        NewSucceededExtraction(
            report_id=report_id,
            model="gemini-2.5-flash",
            prompt_version="v1",
            output=ExtractionOutput.model_validate(output),
            embedding=deterministic_vector("x"),
            embedding_model="gemini-embedding-001",
            latency_ms=5,
            gemini_calls=1,
        )
    )


def _count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_classified_report_becomes_an_incident(session: Session) -> None:
    report = _report(
        session, location="SRID=4326;POINT(-121.8747 37.6624)", location_accuracy_m=25.0
    )
    extraction_id = _extraction(session, report.id, damage_type="flooding")

    result = _pipeline().place_report(session, report.id, extraction_id)

    assert result.already_placed is False
    assert result.event_kind is EventKind.CREATE
    incident = session.get(Incident, result.incident_id)
    assert incident is not None
    assert incident.damage_type == "flooding"
    assert incident.radius_m == 25.0
    assert incident.report_count == 1
    assert incident.version == 1
    assert incident.centroid is not None
    event = session.scalars(select(IncidentEvent)).one()
    assert event.kind == "create"
    assert event.actor == "system"
    assert event.evidence == {"reason": "standalone_placeholder"}
    link = session.scalars(select(IncidentReport)).one()
    assert (link.report_id, link.incident_id, link.added_by_event_id) == (
        report.id,
        incident.id,
        event.id,
    )


def test_small_accuracy_gives_a_10_m_radius(session: Session) -> None:
    report = _report(session, location_accuracy_m=4.0)

    result = _pipeline().place_report(session, report.id, _extraction(session, report.id))

    incident = session.get(Incident, result.incident_id)
    assert incident is not None
    assert incident.radius_m == 10.0


def test_location_without_accuracy_gives_a_10_m_radius(session: Session) -> None:
    report = _report(session, location_accuracy_m=None)

    result = _pipeline().place_report(session, report.id, _extraction(session, report.id))

    incident = session.get(Incident, result.incident_id)
    assert incident is not None
    assert incident.radius_m == 10.0


def test_no_location_is_still_placed(session: Session) -> None:
    report = _report(
        session, location=None, location_accuracy_m=None, location_source=LocationSource.NONE
    )

    result = _pipeline().place_report(session, report.id, _extraction(session, report.id))

    incident = session.get(Incident, result.incident_id)
    assert incident is not None
    assert incident.centroid is None
    assert incident.radius_m is None
    assert _count(session, IncidentReport) == 1


def test_unclassified_placement(session: Session) -> None:
    report = _report(session)

    result = _pipeline().place_report(session, report.id, None)

    incident = session.get(Incident, result.incident_id)
    assert incident is not None
    assert incident.damage_type is None
    event = session.scalars(select(IncidentEvent)).one()
    assert event.evidence == {"reason": "unclassified"}


def test_already_placed_writes_nothing(session: Session) -> None:
    report = _report(session)
    extraction_id = _extraction(session, report.id)
    first = _pipeline().place_report(session, report.id, extraction_id)

    second = _pipeline().place_report(session, report.id, extraction_id)

    assert second.already_placed is True
    assert second.incident_id == first.incident_id
    assert _count(session, Incident) == 1
    assert _count(session, IncidentEvent) == 1
    assert _count(session, IncidentReport) == 1


def test_placeholder_priority_is_null_not_zero(session: Session) -> None:
    classified = _report(session)
    unclassified = _report(session)

    placed = [
        _pipeline().place_report(session, classified.id, _extraction(session, classified.id)),
        _pipeline().place_report(session, unclassified.id, None),
    ]
    session.expire_all()

    for result in placed:
        incident = session.get(Incident, result.incident_id)
        assert incident is not None
        assert incident.priority is None
        assert incident.priority_reasons == []


def test_people_in_danger_does_not_change_priority(session: Session) -> None:
    report = _report(session)
    extraction_id = _extraction(session, report.id, people_in_danger=True)

    result = _pipeline().place_report(session, report.id, extraction_id)
    session.expire_all()

    incident = session.get(Incident, result.incident_id)
    assert incident is not None
    assert incident.priority is None
    assert incident.priority_reasons == []


def test_pipeline_never_commits(session: Session) -> None:
    report = _report(session)
    session.commit()

    _pipeline().place_report(session, report.id, None)
    session.rollback()

    assert _count(session, Incident) == 0
