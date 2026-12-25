"""The pure pieces of the incident detail: extraction state, join evidence, `can_undo`,
the emergency flag, the location source and the builder."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.domain.enums import (
    Actor,
    DamageType,
    EventKind,
    IncidentStatus,
    JobStatus,
    LocationSource,
    Severity,
    SourceType,
)
from app.domain.incident_detail import (
    ActiveLink,
    DetailEventRow,
    DetailExtractionRow,
    DetailHeader,
    DetailReportRow,
    ExtractionState,
    MergeEvidence,
    WorkOrderSummary,
    build_detail,
    can_undo,
    extraction_view,
    location_source,
    merge_evidence_for,
    people_in_danger,
)
from app.domain.incidents import LatLon, PriorityBand, PriorityReason

INCIDENT = uuid.uuid4()
NOW = datetime(2026, 12, 24, 14, 0, tzinfo=UTC)
MIN_CONFIDENCE = 0.4


def extraction(**changes: Any) -> DetailExtractionRow:
    fields: dict[str, Any] = {
        "model": "gemini-3.5-flash-lite",
        "damage_type": DamageType.FALLEN_TREE,
        "severity": Severity.HIGH,
        "hazards": {"road_blocked": True},
        "summary": "Oak across Main St",
        "people_in_danger": False,
        "confidence": 0.86,
    }
    fields.update(changes)
    return DetailExtractionRow(**fields)


def report(
    added_by: uuid.UUID | None = None,
    *,
    current: DetailExtractionRow | None = None,
    job_status: JobStatus | None = JobStatus.DONE,
    accuracy_m: float | None = 10.0,
    source: LocationSource = LocationSource.GPS,
    located: bool = True,
    minutes: int = 0,
) -> DetailReportRow:
    return DetailReportRow(
        id=uuid.uuid4(),
        source=SourceType.RESIDENT,
        text="Tree down",
        has_photo=False,
        location=LatLon(lat=37.66, lon=-121.87) if located else None,
        location_accuracy_m=accuracy_m if located else None,
        location_source=source if located else LocationSource.NONE,
        submitted_at=NOW + timedelta(minutes=minutes),
        received_at=NOW + timedelta(minutes=minutes),
        added_by_event_id=added_by or uuid.uuid4(),
        extraction=current if current is not None else extraction(),
        job_status=job_status,
    )


def event(
    kind: EventKind = EventKind.MERGE,
    *,
    incident_id: uuid.UUID = INCIDENT,
    evidence: dict[str, Any] | None = None,
    undone_by: uuid.UUID | None = None,
    minutes: int = 0,
) -> DetailEventRow:
    return DetailEventRow(
        id=uuid.uuid4(),
        incident_id=incident_id,
        kind=kind,
        actor=Actor.SYSTEM,
        evidence=evidence or {},
        created_at=NOW + timedelta(minutes=minutes),
        reverses_event_id=None,
        undone_by_event_id=undone_by,
    )


def links(*pairs: tuple[uuid.UUID, uuid.UUID]) -> list[ActiveLink]:
    return [ActiveLink(report_id=r, added_by_event_id=e) for r, e in pairs]


# extraction_view


def test_succeeded_extraction_is_shown() -> None:
    view = extraction_view(report(), MIN_CONFIDENCE)

    assert view.status is ExtractionState.SUCCEEDED
    assert view.damage_type is DamageType.FALLEN_TREE
    assert view.confidence == 0.86
    assert view.low_confidence is False


@pytest.mark.parametrize(
    ("confidence", "low"), [(0.39, True), (0.40, False), (None, True)], ids=str
)
def test_low_confidence_is_below_the_threshold(confidence: float | None, low: bool) -> None:
    view = extraction_view(report(current=extraction(confidence=confidence)), MIN_CONFIDENCE)

    assert view.low_confidence is low


def _without_extraction(job_status: JobStatus | None) -> DetailReportRow:
    return replace(report(), extraction=None, job_status=job_status)


@pytest.mark.parametrize(
    ("job_status", "state"),
    [
        (JobStatus.FAILED, ExtractionState.FAILED),
        (JobStatus.DONE, ExtractionState.FAILED),
        (JobStatus.PROCESSING, ExtractionState.PENDING),
        (JobStatus.PENDING, ExtractionState.PENDING),
        (None, ExtractionState.PENDING),
    ],
    ids=str,
)
def test_failed_or_pending_without_a_succeeded_extraction(
    job_status: JobStatus | None, state: ExtractionState
) -> None:
    view = extraction_view(_without_extraction(job_status), MIN_CONFIDENCE)

    assert view.status is state
    assert view.damage_type is None
    assert view.low_confidence is False


# merge_evidence_for


def test_join_evidence_is_copied_with_the_matched_time() -> None:
    matched = uuid.uuid4()
    join = event(
        evidence={
            "report_ids": ["x"],
            "absorbed_incident_id": None,
            "matched_report_id": str(matched),
            "distance_m": 34.2,
            "similarity": 0.91,
            "time_gap_s": 420,
        }
    )
    sent = NOW - timedelta(minutes=7)

    evidence = merge_evidence_for(report(join.id), {join.id: join}, {matched: sent})

    assert evidence == MergeEvidence(
        matched_report_id=matched,
        matched_report_submitted_at=sent,
        distance_m=34.2,
        similarity=0.91,
        time_gap_s=420,
        absorbed_incident_id=None,
    )


def test_absorb_evidence_names_only_the_absorbed_incident() -> None:
    absorbed = uuid.uuid4()
    absorb = event(
        evidence={
            "report_ids": ["x"],
            "absorbed_incident_id": str(absorbed),
            "survivor_incident_id": str(INCIDENT),
        }
    )

    evidence = merge_evidence_for(report(absorb.id), {absorb.id: absorb}, {})

    assert evidence == MergeEvidence(
        matched_report_id=None,
        matched_report_submitted_at=None,
        distance_m=None,
        similarity=None,
        time_gap_s=None,
        absorbed_incident_id=absorbed,
    )


@pytest.mark.parametrize("kind", [EventKind.CREATE, EventKind.UNDO], ids=str)
def test_create_and_undo_joins_have_no_merge_evidence(kind: EventKind) -> None:
    joined = event(kind)

    assert merge_evidence_for(report(joined.id), {joined.id: joined}, {}) is None


def test_unknown_joining_event_has_no_merge_evidence() -> None:
    assert merge_evidence_for(report(), {}, {}) is None


# can_undo


def _join_event(**changes: Any) -> DetailEventRow:
    return event(evidence={"report_ids": ["x"], "absorbed_incident_id": None}, **changes)


def test_can_undo_per_merge_event() -> None:
    join = _join_event()
    members = links((uuid.uuid4(), uuid.uuid4()), (uuid.uuid4(), join.id))

    assert can_undo(join, INCIDENT, IncidentStatus.OPEN, members) is True


def test_can_undo_false_when_not_a_merge() -> None:
    split = event(EventKind.SPLIT)
    members = links((uuid.uuid4(), uuid.uuid4()), (uuid.uuid4(), split.id))

    assert can_undo(split, INCIDENT, IncidentStatus.OPEN, members) is False


def test_can_undo_false_on_another_incident() -> None:
    join = _join_event(incident_id=uuid.uuid4())
    members = links((uuid.uuid4(), uuid.uuid4()), (uuid.uuid4(), join.id))

    assert can_undo(join, INCIDENT, IncidentStatus.OPEN, members) is False


def test_can_undo_false_for_the_absorbed_half() -> None:
    absorbed_half = event(evidence={"absorbed_incident_id": str(INCIDENT)})
    members = links((uuid.uuid4(), uuid.uuid4()), (uuid.uuid4(), absorbed_half.id))

    assert can_undo(absorbed_half, INCIDENT, IncidentStatus.OPEN, members) is False


def test_can_undo_false_when_already_undone() -> None:
    join = _join_event(undone_by=uuid.uuid4())
    members = links((uuid.uuid4(), uuid.uuid4()), (uuid.uuid4(), join.id))

    assert can_undo(join, INCIDENT, IncidentStatus.OPEN, members) is False


@pytest.mark.parametrize("status", [IncidentStatus.CLOSED, IncidentStatus.MERGED], ids=str)
def test_can_undo_false_when_closed(status: IncidentStatus) -> None:
    join = _join_event()
    members = links((uuid.uuid4(), uuid.uuid4()), (uuid.uuid4(), join.id))

    assert can_undo(join, INCIDENT, status, members) is False


def test_can_undo_false_when_none_of_its_reports_remain() -> None:
    join = _join_event()
    members = links((uuid.uuid4(), uuid.uuid4()), (uuid.uuid4(), uuid.uuid4()))

    assert can_undo(join, INCIDENT, IncidentStatus.OPEN, members) is False


def test_can_undo_false_when_every_report_came_from_it() -> None:
    join = _join_event()
    members = links((uuid.uuid4(), join.id), (uuid.uuid4(), join.id))

    assert can_undo(join, INCIDENT, IncidentStatus.OPEN, members) is False


# people_in_danger and location_source


def test_people_in_danger_any_report() -> None:
    calm = report()
    low_but_flagged = report(current=extraction(confidence=0.1, people_in_danger=True))

    assert people_in_danger([calm]) is False
    assert people_in_danger([calm, low_but_flagged]) is True
    assert people_in_danger([replace(calm, extraction=None)]) is False


def test_location_source_is_the_most_precise_located_report() -> None:
    centroid = LatLon(lat=37.66, lon=-121.87)
    rough = report(accuracy_m=80.0, source=LocationSource.EXIF)
    precise = report(accuracy_m=5.0, source=LocationSource.GPS)
    unknown_accuracy = report(accuracy_m=None, source=LocationSource.MANUAL)
    nowhere = report(located=False)

    assert location_source([rough, unknown_accuracy, precise, nowhere], centroid) is (
        LocationSource.GPS
    )
    assert location_source([unknown_accuracy, rough], centroid) is LocationSource.EXIF
    assert location_source([nowhere], centroid) is LocationSource.NONE
    assert location_source([precise], None) is LocationSource.NONE


# build_detail


def _header(**changes: Any) -> DetailHeader:
    fields: dict[str, Any] = {
        "id": INCIDENT,
        "status": IncidentStatus.OPEN,
        "closed_reason": None,
        "version": 4,
        "damage_type": DamageType.FALLEN_TREE,
        "priority": 82,
        "priority_reasons": (PriorityReason(code="ROAD_BLOCKED", label="Road", points=30),),
        "centroid": LatLon(lat=37.66, lon=-121.87),
        "radius_m": 35.0,
        "updated_at": NOW,
        "merged_into_id": None,
    }
    fields.update(changes)
    return DetailHeader(**fields)


def test_build_detail_puts_the_pieces_together() -> None:
    create = event(EventKind.CREATE, minutes=0)
    join = event(
        evidence={"report_ids": ["b"], "absorbed_incident_id": None, "actor_name": "Sam"},
        minutes=5,
    )
    first, second = report(create.id, minutes=0), report(join.id, minutes=5)
    order = WorkOrderSummary(
        id=uuid.uuid4(),
        status="draft",
        is_stale=False,
        stale_reason=None,
        drafted_at=NOW,
        decided_by=None,
        decided_at=None,
        rejection_reason=None,
        description_source="llm",
        can_draft=False,
    )

    detail = build_detail(
        header=_header(),
        redirected_from=None,
        reports=[first, second],
        links=links((first.id, create.id), (second.id, join.id)),
        events=[join, create],
        matched_times={},
        min_confidence=MIN_CONFIDENCE,
        max_score=100,
        work_order=order,
    )

    assert [r.row.id for r in detail.reports] == [first.id, second.id]
    assert detail.reports[0].merge_evidence is None
    assert detail.reports[1].merge_evidence is not None
    assert [h.event.id for h in detail.history] == [join.id, create.id]
    assert [h.can_undo for h in detail.history] == [True, False]
    assert detail.history[0].actor_name == "Sam"
    assert detail.history[1].actor_name is None
    assert detail.priority_band is PriorityBand.HIGH
    assert detail.priority_capped is False
    assert detail.location_source is LocationSource.GPS
    assert detail.people_in_danger is False
    assert detail.min_confidence == MIN_CONFIDENCE
    assert detail.work_order == order


def test_build_detail_flags_a_capped_priority() -> None:
    reasons = (
        PriorityReason(code="A", label="a", points=70),
        PriorityReason(code="B", label="b", points=50),
    )

    detail = build_detail(
        header=_header(priority=100, priority_reasons=reasons),
        redirected_from=uuid.uuid4(),
        reports=[],
        links=[],
        events=[],
        matched_times={},
        min_confidence=MIN_CONFIDENCE,
        max_score=100,
        work_order=None,
    )

    assert detail.priority_capped is True
    assert detail.redirected_from is not None
