"""Request validation and the detail's wire shape (snake_case keys, `Z` timestamps)."""

import re
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.api.schemas.incident_detail import (
    NOTE_MAX_LENGTH,
    SPLIT_MAX_REPORTS,
    CloseRequest,
    IncidentDetailResponse,
    IncidentStatusResponse,
    ReopenRequest,
    SplitRequest,
    SplitResponse,
    UndoMergeRequest,
    UndoMergeResponse,
)
from app.domain.enums import (
    Actor,
    ClosedReason,
    DamageType,
    EventKind,
    IncidentStatus,
    JobStatus,
    LocationSource,
    Severity,
    SourceType,
)
from app.domain.incident_detail import (
    DetailEventRow,
    DetailExtractionRow,
    DetailHeader,
    DetailReportRow,
    IncidentSummary,
    WorkOrderSummary,
    build_detail,
)
from app.domain.incidents import LatLon, PriorityReason
from app.managers.incident_action_manager import SplitOutcome, StatusOutcome, UndoOutcome

Z_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
NOW = datetime(2026, 12, 24, 14, 5, tzinfo=UTC)
ID = uuid.uuid4()


# Requests


def _split(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "incident_id": str(ID),
        "report_ids": [str(uuid.uuid4())],
        "expected_version": 3,
    }
    body.update(changes)
    return body


def test_split_request_deduplicates_report_ids() -> None:
    same = str(uuid.uuid4())

    request = SplitRequest.model_validate(_split(report_ids=[same, same]))

    assert request.report_ids == [uuid.UUID(same)]


@pytest.mark.parametrize(
    "body",
    [
        _split(report_ids=[]),
        _split(report_ids=[str(uuid.uuid4()) for _ in range(SPLIT_MAX_REPORTS + 1)]),
        _split(surprise=True),
        _split(incident_id="not-a-uuid"),
        _split(expected_version=0),
    ],
    ids=["empty", "too_many", "unknown_key", "bad_id", "version_zero"],
)
def test_split_request_rejects(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SplitRequest.model_validate(body)


def test_split_request_allows_the_maximum() -> None:
    body = _split(report_ids=[str(uuid.uuid4()) for _ in range(SPLIT_MAX_REPORTS)])

    assert len(SplitRequest.model_validate(body).report_ids) == SPLIT_MAX_REPORTS


def test_undo_request_shape() -> None:
    event_id = uuid.uuid4()
    request = UndoMergeRequest.model_validate(
        {"incident_id": str(ID), "event_id": str(event_id), "expected_version": 2}
    )

    assert request.event_id == event_id
    with pytest.raises(ValidationError):
        UndoMergeRequest.model_validate({"incident_id": str(ID), "expected_version": 2})


def _close(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"incident_id": str(ID), "expected_version": 1, "reason": "resolved"}
    body.update(changes)
    return body


def test_close_request_strips_the_note() -> None:
    assert CloseRequest.model_validate(_close(note="  Crew cleared it  ")).note == (
        "Crew cleared it"
    )
    assert CloseRequest.model_validate(_close(note="   ")).note is None
    assert CloseRequest.model_validate(_close()).note is None
    assert CloseRequest.model_validate(_close()).reason is ClosedReason.RESOLVED


def test_close_request_allows_the_longest_note() -> None:
    note = "x" * NOTE_MAX_LENGTH

    assert CloseRequest.model_validate(_close(note=note)).note == note


@pytest.mark.parametrize(
    "body",
    [
        _close(reason="bored"),
        _close(note="x" * (NOTE_MAX_LENGTH + 1)),
        _close(actor_name="Mallory"),
        _close(reason=None),
    ],
    ids=["bad_reason", "long_note", "actor_name_in_body", "no_reason"],
)
def test_close_request_rejects(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CloseRequest.model_validate(body)


def test_reopen_request_forbids_extra_keys() -> None:
    assert ReopenRequest.model_validate({"incident_id": str(ID), "expected_version": 2})
    with pytest.raises(ValidationError):
        ReopenRequest.model_validate(
            {"incident_id": str(ID), "expected_version": 2, "reason": "resolved"}
        )


# Responses


def _detail_json() -> dict[str, Any]:
    create, join = uuid.uuid4(), uuid.uuid4()
    matched = uuid.uuid4()
    header = DetailHeader(
        id=ID,
        status=IncidentStatus.OPEN,
        closed_reason=None,
        version=4,
        damage_type=DamageType.FALLEN_TREE,
        priority=82,
        priority_reasons=(PriorityReason(code="ROAD_BLOCKED", label="Road is blocked", points=30),),
        centroid=LatLon(lat=37.66, lon=-121.87),
        radius_m=35.0,
        updated_at=NOW,
        merged_into_id=None,
    )

    def report(added_by: uuid.UUID, *, photo: bool, extracted: bool) -> DetailReportRow:
        return DetailReportRow(
            id=uuid.uuid4(),
            source=SourceType.RESIDENT,
            text="Huge tree down",
            has_photo=photo,
            location=LatLon(lat=37.66, lon=-121.87),
            location_accuracy_m=12.0,
            location_source=LocationSource.GPS,
            submitted_at=NOW,
            received_at=NOW,
            added_by_event_id=added_by,
            extraction=DetailExtractionRow(
                model="gemini-3.5-flash-lite",
                damage_type=DamageType.FALLEN_TREE,
                severity=Severity.HIGH,
                hazards={"road_blocked": True},
                summary="Oak across Main St",
                people_in_danger=False,
                confidence=0.86,
            )
            if extracted
            else None,
            job_status=JobStatus.PROCESSING,
        )

    events = [
        DetailEventRow(
            id=join,
            incident_id=ID,
            kind=EventKind.MERGE,
            actor=Actor.SYSTEM,
            evidence={"report_ids": ["b"], "matched_report_id": str(matched), "distance_m": 34},
            created_at=NOW,
            reverses_event_id=None,
            undone_by_event_id=None,
        ),
        DetailEventRow(
            id=create,
            incident_id=ID,
            kind=EventKind.CREATE,
            actor=Actor.SYSTEM,
            evidence={},
            created_at=NOW,
            reverses_event_id=None,
            undone_by_event_id=None,
        ),
    ]
    detail = build_detail(
        header=header,
        redirected_from=None,
        reports=[
            report(create, photo=True, extracted=True),
            report(join, photo=False, extracted=False),
        ],
        links=[],
        events=events,
        matched_times={matched: NOW},
        min_confidence=0.4,
        max_score=100,
        work_order=WorkOrderSummary(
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
        ),
    )
    return IncidentDetailResponse.from_detail(detail).model_dump(mode="json")


def test_detail_has_the_documented_keys() -> None:
    body = _detail_json()

    assert set(body) == {
        "id",
        "redirected_from",
        "status",
        "closed_reason",
        "version",
        "damage_type",
        "priority",
        "priority_band",
        "priority_capped",
        "priority_reasons",
        "centroid",
        "radius_m",
        "location_source",
        "people_in_danger",
        "min_confidence",
        "updated_at",
        "reports",
        "history",
        "work_order",
    }
    assert body["priority_band"] == "high"
    assert body["centroid"] == {"lat": 37.66, "lon": -121.87}
    assert set(body["reports"][0]) == {
        "id",
        "source",
        "text",
        "photo_url",
        "location",
        "location_accuracy_m",
        "location_source",
        "submitted_at",
        "received_at",
        "extraction",
        "joined_by_event_id",
        "merge_evidence",
    }
    assert set(body["history"][0]) == {
        "id",
        "kind",
        "actor",
        "actor_name",
        "created_at",
        "evidence",
        "can_undo",
        "undone_by_event_id",
    }
    assert set(body["work_order"]) == {
        "id",
        "status",
        "is_stale",
        "stale_reason",
        "drafted_at",
        "decided_by",
        "decided_at",
        "rejection_reason",
        "description_source",
        "can_draft",
    }


def test_photo_url_points_at_the_photo_endpoint() -> None:
    first, second = _detail_json()["reports"]

    assert first["photo_url"] == f"/api/v1/report/photo?report_id={first['id']}"
    assert second["photo_url"] is None


def test_extraction_is_a_status_only_object_until_it_succeeds() -> None:
    first, second = _detail_json()["reports"]

    assert first["extraction"] == {
        "status": "succeeded",
        "model": "gemini-3.5-flash-lite",
        "damage_type": "fallen_tree",
        "severity": "high",
        "hazards": {"road_blocked": True},
        "summary": "Oak across Main St",
        "people_in_danger": False,
        "confidence": 0.86,
        "low_confidence": False,
    }
    assert second["extraction"] == {"status": "pending"}


def test_merge_evidence_keys() -> None:
    first, second = _detail_json()["reports"]

    assert first["merge_evidence"] is None
    assert set(second["merge_evidence"]) == {
        "matched_report_id",
        "matched_report_submitted_at",
        "distance_m",
        "similarity",
        "time_gap_s",
        "absorbed_incident_id",
    }
    assert second["merge_evidence"]["distance_m"] == 34


def test_datetimes_end_in_z() -> None:
    body = _detail_json()

    stamps = [
        body["updated_at"],
        body["reports"][0]["submitted_at"],
        body["reports"][0]["received_at"],
        body["history"][0]["created_at"],
        body["reports"][1]["merge_evidence"]["matched_report_submitted_at"],
        body["work_order"]["drafted_at"],
    ]
    assert all(Z_TIMESTAMP.match(s) for s in stamps), stamps


def _summary(version: int) -> IncidentSummary:
    return IncidentSummary(id=uuid.uuid4(), version=version, report_count=2, priority=None)


def test_action_responses() -> None:
    split = SplitResponse.from_outcome(
        SplitOutcome(source=_summary(5), created=_summary(1), merge_blocks_created=2)
    ).model_dump(mode="json")
    moved = uuid.uuid4()
    undo = UndoMergeResponse.from_outcome(
        UndoOutcome(
            source=_summary(6),
            target=_summary(2),
            restored=True,
            report_ids_moved=(moved,),
            report_ids_skipped=(),
            merge_blocks_created=1,
        )
    ).model_dump(mode="json")
    status = IncidentStatusResponse.from_outcome(
        StatusOutcome(
            id=ID, status=IncidentStatus.CLOSED, closed_reason=ClosedReason.DUPLICATE, version=2
        )
    ).model_dump(mode="json")

    assert set(split) == {"source", "created", "merge_blocks_created"}
    assert set(split["source"]) == {"id", "version", "report_count", "priority"}
    assert set(undo) == {
        "source",
        "target",
        "report_ids_moved",
        "report_ids_skipped",
        "merge_blocks_created",
    }
    assert undo["target"]["restored"] is True
    assert undo["report_ids_moved"] == [str(moved)]
    assert status == {"id": str(ID), "status": "closed", "closed_reason": "duplicate", "version": 2}
