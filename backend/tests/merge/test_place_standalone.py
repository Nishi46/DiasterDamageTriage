"""`place` paths that never merge: already placed, unclassified, low confidence, no
location, no embedding. None of them takes the type lock (spec, Concurrency)."""

import pytest
from sqlalchemy import text, update
from sqlalchemy.orm import Session

from app.domain.enums import EventKind
from app.models.reports import ReportExtraction
from tests.merge.helpers import (
    add_report,
    count_rows,
    events,
    incident_row,
    make_manager,
    place_report,
)

THRESHOLD_KEYS = {
    "max_distance_m",
    "time_window_h",
    "min_similarity",
    "min_confidence",
    "allow_incident_merge",
}


def advisory_locks(session: Session) -> int:
    count: int = session.execute(
        text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()")
    ).scalar_one()
    return count


def test_already_placed_writes_nothing(session: Session) -> None:
    manager, spy = make_manager()
    first = place_report(session, manager)
    before = count_rows(session)
    spy.calls.clear()

    added_again = manager.place(session, first.report_id, None)

    assert added_again.already_placed is True
    assert added_again.incident_id == first.incident_id
    assert count_rows(session) == before
    assert spy.calls == []


def test_unclassified_is_standalone(session: Session) -> None:
    manager, spy = make_manager()
    added = add_report(session, extraction=False)

    result = manager.place(session, added.report_id, None)

    assert result.already_placed is False
    assert result.event_kind is EventKind.CREATE
    incident = incident_row(session, result.incident_id)
    assert incident.damage_type is None
    assert incident.version == 1
    assert incident.report_count == 1
    [event] = events(session, result.incident_id)
    assert event.kind == "create"
    assert event.actor == "system"
    assert event.evidence["reason"] == "unclassified"
    assert event.evidence["report_id"] == str(added.report_id)
    assert event.evidence["nearest_rejected"] is None
    assert set(event.evidence["thresholds"]) == THRESHOLD_KEYS
    assert spy.calls == [[result.incident_id]]
    assert advisory_locks(session) == 0


def test_low_confidence_is_unclassified_standalone(session: Session) -> None:
    manager, spy = make_manager()
    other = place_report(session, manager)

    placed = place_report(session, manager, confidence=0.1)

    assert placed.incident_id != other.incident_id
    assert incident_row(session, placed.incident_id).damage_type is None
    [event] = events(session, placed.incident_id)
    assert event.evidence["reason"] == "low_confidence"
    assert event.evidence["confidence"] == 0.1
    assert spy.calls[-1] == [placed.incident_id]


def test_low_confidence_takes_no_lock(session: Session) -> None:
    manager, _ = make_manager()

    place_report(session, manager, confidence=0.1)

    assert advisory_locks(session) == 0


def test_confidence_at_threshold_can_merge(session: Session) -> None:
    manager, _ = make_manager()
    first = place_report(session, manager)

    placed = place_report(session, manager, confidence=0.4)

    assert placed.incident_id == first.incident_id
    assert placed.result.event_kind is EventKind.MERGE


def test_wiring_threshold_comes_from_settings(session: Session) -> None:
    manager, _ = make_manager(extraction_min_confidence=0.95)

    placed = place_report(session, manager, confidence=0.9)

    [event] = events(session, placed.incident_id)
    assert event.evidence["reason"] == "low_confidence"
    assert event.evidence["thresholds"]["min_confidence"] == 0.95


def test_no_location_is_standalone_and_takes_no_lock(session: Session) -> None:
    manager, spy = make_manager()
    place_report(session, manager, damage_type="flooding")
    session.commit()  # releases that placement's type lock

    placed = place_report(session, manager, at=None, damage_type="flooding")

    incident = incident_row(session, placed.incident_id)
    assert incident.damage_type == "flooding"
    assert incident.centroid is None
    assert incident.radius_m is None
    [event] = events(session, placed.incident_id)
    assert event.evidence["reason"] == "no_location"
    assert spy.calls[-1] == [placed.incident_id]
    assert advisory_locks(session) == 0


def test_no_embedding_is_standalone(session: Session) -> None:
    manager, _ = make_manager()
    place_report(session, manager)
    session.commit()  # releases that placement's type lock
    added = add_report(session)
    session.execute(
        update(ReportExtraction)
        .where(ReportExtraction.id == added.extraction_id)
        .values(embedding=None)
    )

    result = manager.place(session, added.report_id, added.extraction_id)

    [event] = events(session, result.incident_id)
    assert event.evidence["reason"] == "no_embedding"
    assert incident_row(session, result.incident_id).damage_type == "fallen_tree"
    assert advisory_locks(session) == 0


def test_first_located_report_is_a_new_incident_with_its_radius(session: Session) -> None:
    manager, spy = make_manager()

    placed = place_report(session, manager, accuracy_m=25.0)

    incident = incident_row(session, placed.incident_id)
    assert incident.damage_type == "fallen_tree"
    assert incident.radius_m == pytest.approx(25.0)
    assert incident.centroid is not None
    assert incident.version == 1
    [event] = events(session, placed.incident_id)
    assert event.evidence["reason"] == "no_candidate"
    assert event.evidence["nearest_rejected"] is None
    assert spy.calls == [[placed.incident_id]]


def test_unknown_extraction_fails(session: Session) -> None:
    import uuid

    manager, _ = make_manager()
    added = add_report(session, extraction=False)

    with pytest.raises(LookupError):
        manager.place(session, added.report_id, uuid.uuid4())


def test_place_never_commits(session: Session) -> None:
    manager, _ = make_manager()
    added = add_report(session)
    session.commit()

    manager.place(session, added.report_id, added.extraction_id)
    session.rollback()

    assert count_rows(session)["incidents"] == 0
