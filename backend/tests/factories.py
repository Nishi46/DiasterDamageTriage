"""Builders for ORM rows with valid defaults. Override any field by keyword."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.domain.enums import (
    Actor,
    DamageType,
    EventKind,
    ExtractionStatus,
    IncidentStatus,
    LocationSource,
    SourceType,
    WorkOrderStatus,
)
from app.models.incidents import Incident, IncidentEvent, IncidentReport, MergeBlock
from app.models.reports import Report, ReportExtraction
from app.models.work_orders import WorkOrder, WorkOrderLlmCall

EMBEDDING_DIMENSIONS = 768


def make_report(**overrides: Any) -> Report:
    now = datetime.now(UTC)
    fields: dict[str, Any] = {
        "client_submission_id": str(uuid.uuid4()),
        "source": SourceType.RESIDENT,
        "text": "Tree down across Maple St",
        "location": "SRID=4326;POINT(-122.4194 37.7749)",
        "location_accuracy_m": 8.0,
        "location_source": LocationSource.GPS,
        "content_hash": uuid.uuid4().hex,
        "submitted_at": now,
        "received_at": now,
    }
    fields.update(overrides)
    return Report(**fields)


def make_extraction(report_id: uuid.UUID, **overrides: Any) -> ReportExtraction:
    fields: dict[str, Any] = {
        "report_id": report_id,
        "status": ExtractionStatus.SUCCEEDED,
        "model": "gemini-2.5-flash",
        "prompt_version": "v1",
        "damage_type": "fallen_tree",
        "severity": "high",
        "hazards": {"road_blocked": True},
        "embedding": [0.01] * EMBEDDING_DIMENSIONS,
        "embedding_model": "gemini-embedding-001",
    }
    fields.update(overrides)
    return ReportExtraction(**fields)


def make_incident(**overrides: Any) -> Incident:
    fields: dict[str, Any] = {"status": IncidentStatus.OPEN}
    if overrides.get("status") == IncidentStatus.CLOSED:
        # Migration 0008: a closed incident always has a reason.
        fields["closed_reason"] = "resolved"
    fields.update(overrides)
    return Incident(**fields)


def make_event(incident_id: uuid.UUID, **overrides: Any) -> IncidentEvent:
    fields: dict[str, Any] = {
        "incident_id": incident_id,
        "kind": EventKind.CREATE,
        "actor": Actor.SYSTEM,
    }
    fields.update(overrides)
    return IncidentEvent(**fields)


def make_link(**overrides: Any) -> IncidentReport:
    fields: dict[str, Any] = {
        "report_id": uuid.uuid4(),
        "incident_id": uuid.uuid4(),
        "added_by_event_id": uuid.uuid4(),
    }
    fields.update(overrides)
    return IncidentReport(**fields)


def ordered_pair() -> tuple[uuid.UUID, uuid.UUID]:
    first, second = sorted((uuid.uuid4(), uuid.uuid4()))
    return first, second


def make_merge_block(**overrides: Any) -> MergeBlock:
    report_a_id, report_b_id = ordered_pair()
    fields: dict[str, Any] = {
        "report_a_id": report_a_id,
        "report_b_id": report_b_id,
        "created_by_event_id": uuid.uuid4(),
    }
    fields.update(overrides)
    return MergeBlock(**fields)


# Downtown Pleasanton (TOWN_CENTER), so seeded incidents sit inside TOWN_BBOX.
PLEASANTON_POINT = "SRID=4326;POINT(-121.8747 37.6624)"
DEFAULT_SUMMARY = "Large oak across both lanes of Main St."


def default_raw_output(**overrides: Any) -> dict[str, Any]:
    output: dict[str, Any] = {
        "damage_type": "fallen_tree",
        "severity": "high",
        "hazards": {
            "road_blocked": True,
            "live_wire": False,
            "structure_hit": False,
            "vehicle_involved": False,
            "water_depth": "none",
        },
        "summary": DEFAULT_SUMMARY,
        "location_hint": None,
        "people_in_danger": False,
        "confidence": 0.9,
    }
    output.update(overrides)
    return output


@dataclass(frozen=True)
class ReportSpec:
    """One report for `seed_incident`. `active=False` links it, then soft-deletes the link."""

    received_at: datetime | None = None
    location: str | None = PLEASANTON_POINT
    accuracy_m: float | None = 8.0
    source: LocationSource = LocationSource.GPS
    extraction_raw_output: dict[str, Any] = field(default_factory=default_raw_output)
    # None writes no extraction row at all (the report hasn't been processed yet).
    extraction_status: ExtractionStatus | None = ExtractionStatus.SUCCEEDED
    extraction_created_at: datetime | None = None
    active: bool = True


def seed_incident(
    session: Session,
    *,
    priority: int | None = None,
    damage_type: DamageType | str | None = DamageType.FALLEN_TREE,
    status: IncidentStatus = IncidentStatus.OPEN,
    centroid: str | None = PLEASANTON_POINT,
    radius_m: float | None = 25.0,
    reasons: Sequence[dict[str, Any]] = (),
    reports: Sequence[ReportSpec] = (ReportSpec(),),
    **incident_overrides: Any,
) -> Incident:
    """An incident with its reports, extractions, links and `create` event, flushed not committed.

    Inactive reports are removed by a `split` event, as a real split would do.
    """
    active_count = sum(spec.active for spec in reports)
    fields: dict[str, Any] = {
        "status": status,
        "damage_type": damage_type,
        "centroid": centroid,
        "radius_m": radius_m,
        "priority": priority,
        "priority_reasons": list(reasons),
        "report_count": active_count,
    }
    if status == IncidentStatus.MERGED:
        fields["merged_into_id"] = uuid.uuid4()
    fields.update(incident_overrides)
    incident = make_incident(**fields)
    session.add(incident)
    session.flush()

    create_event = make_event(incident.id)
    session.add(create_event)
    session.flush()
    split_event: IncidentEvent | None = None
    if active_count < len(reports):
        split_event = make_event(incident.id, kind=EventKind.SPLIT, actor=Actor.DISPATCHER)
        session.add(split_event)
        session.flush()

    for spec in reports:
        report = make_report(
            location=spec.location,
            location_accuracy_m=spec.accuracy_m,
            location_source=spec.source,
            received_at=spec.received_at or datetime.now(UTC),
        )
        session.add(report)
        session.flush()
        if spec.extraction_status is not None:
            session.add(_seed_extraction(report.id, spec))
        link = make_link(
            report_id=report.id, incident_id=incident.id, added_by_event_id=create_event.id
        )
        if not spec.active:
            assert split_event is not None
            link.removed_by_event_id = split_event.id
            link.deleted_at = datetime.now(UTC)
        session.add(link)
    session.flush()
    return incident


def _seed_extraction(report_id: uuid.UUID, spec: ReportSpec) -> ReportExtraction:
    overrides: dict[str, Any] = {"created_at": spec.extraction_created_at or datetime.now(UTC)}
    if spec.extraction_status == ExtractionStatus.FAILED:
        overrides |= {
            "status": ExtractionStatus.FAILED,
            "damage_type": None,
            "severity": None,
            "hazards": {},
            "raw_output": None,
            "embedding": None,
            "embedding_model": None,
            "error": "MODEL_ERROR",
        }
    else:
        overrides["raw_output"] = spec.extraction_raw_output
    return make_extraction(report_id, **overrides)


def make_work_order_llm_call(**overrides: Any) -> WorkOrderLlmCall:
    fields: dict[str, Any] = {
        "incident_id": uuid.uuid4(),
        "model": "gemini-3.5-flash-lite",
        "prompt_version": "wo-v1",
        "outcome": "succeeded",
        "gemini_calls": 1,
    }
    fields.update(overrides)
    return WorkOrderLlmCall(**fields)


def make_work_order(incident_id: uuid.UUID, **overrides: Any) -> WorkOrder:
    """A template draft; pass `status` with `decided_by`/`decided_at` (and a reason when
    rejected) for a decided one."""
    fields: dict[str, Any] = {
        "incident_id": incident_id,
        "incident_version": 1,
        "incident_report_count": 1,
        "status": WorkOrderStatus.DRAFT,
        "title": "Fallen tree — Main St (1 report)",
        "description": "Fallen tree reported at Main St.",
        "description_source": "template",
        "damage_type": "fallen_tree",
        "hazards": {
            "road_blocked": False,
            "live_wire": False,
            "structure_hit": False,
            "vehicle_involved": False,
            "water_depth": "none",
        },
        "crew_type": "tree_crew",
        "equipment": ["chainsaw"],
        "safety_notes": [],
    }
    if overrides.get("status") in (WorkOrderStatus.APPROVED, WorkOrderStatus.REJECTED):
        fields |= {"decided_by": "Sam", "decided_at": datetime.now(UTC)}
    if overrides.get("status") == WorkOrderStatus.REJECTED:
        fields["rejection_reason"] = "Duplicate"
    fields.update(overrides)
    return WorkOrder(**fields)
