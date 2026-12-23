"""Builders for ORM rows with valid defaults. Override any field by keyword."""

import uuid
from datetime import UTC, datetime
from typing import Any

from app.domain.enums import (
    Actor,
    EventKind,
    ExtractionStatus,
    IncidentStatus,
    LocationSource,
    SourceType,
)
from app.models.incidents import Incident, IncidentEvent, IncidentReport, MergeBlock
from app.models.reports import Report, ReportExtraction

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
