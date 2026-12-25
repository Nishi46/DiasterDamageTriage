"""Request and response bodies for the incident page (Feature 7): `GET /incident` and its
split, undo-merge, close and reopen actions.

Requests forbid unknown keys. `actor_name` never comes from a body: the router takes it
from the dispatcher's session.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from app.api.schemas.incidents import CentroidResponse, PriorityReasonResponse
from app.domain.enums import (
    Actor,
    ClosedReason,
    DamageType,
    EventKind,
    IncidentStatus,
    LocationSource,
    Severity,
    SourceType,
)
from app.domain.incident_detail import (
    DetailReport,
    ExtractionState,
    HistoryEntry,
    IncidentDetail,
    IncidentSummary,
    MergeEvidence,
    WorkOrderSummary,
)
from app.domain.incidents import LatLon, PriorityBand
from app.managers.incident_action_manager import SplitOutcome, StatusOutcome, UndoOutcome

SPLIT_MAX_REPORTS = 200
NOTE_MAX_LENGTH = 500
# Where `routers/report_photo.py` serves a report's photo (behind dispatcher login).
REPORT_PHOTO_PATH = "/api/v1/report/photo"


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


Version = Annotated[int, Field(ge=1)]


class SplitRequest(_Request):
    incident_id: uuid.UUID
    report_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=SPLIT_MAX_REPORTS)]
    expected_version: Version

    @field_validator("report_ids")
    @classmethod
    def _deduplicate(cls, value: list[uuid.UUID]) -> list[uuid.UUID]:
        return list(dict.fromkeys(value))


class UndoMergeRequest(_Request):
    incident_id: uuid.UUID
    event_id: uuid.UUID
    expected_version: Version


def _strip_note(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


NoteText = Annotated[str, Field(max_length=NOTE_MAX_LENGTH)]


class CloseRequest(_Request):
    incident_id: uuid.UUID
    expected_version: Version
    reason: ClosedReason
    note: Annotated[NoteText | None, BeforeValidator(_strip_note)] = None


class ReopenRequest(_Request):
    incident_id: uuid.UUID
    expected_version: Version


# Detail


def _centroid(point: LatLon | None) -> CentroidResponse | None:
    return None if point is None else CentroidResponse(lat=point.lat, lon=point.lon)


class SucceededExtractionResponse(BaseModel):
    status: Literal["succeeded"] = "succeeded"
    model: str | None
    damage_type: DamageType | None
    severity: Severity | None
    hazards: dict[str, Any]
    summary: str | None
    people_in_danger: bool
    confidence: float | None
    low_confidence: bool


class StatusOnlyExtractionResponse(BaseModel):
    """`pending` (not processed yet) or `failed` (the job ended without a result)."""

    status: Literal["pending", "failed"]


class MergeEvidenceResponse(BaseModel):
    matched_report_id: uuid.UUID | None
    matched_report_submitted_at: datetime | None
    distance_m: float | None
    similarity: float | None
    time_gap_s: float | None
    absorbed_incident_id: uuid.UUID | None

    @classmethod
    def from_evidence(cls, evidence: MergeEvidence) -> Self:
        return cls(
            matched_report_id=evidence.matched_report_id,
            matched_report_submitted_at=evidence.matched_report_submitted_at,
            distance_m=evidence.distance_m,
            similarity=evidence.similarity,
            time_gap_s=evidence.time_gap_s,
            absorbed_incident_id=evidence.absorbed_incident_id,
        )


class IncidentReportResponse(BaseModel):
    id: uuid.UUID
    source: SourceType
    text: str | None
    photo_url: str | None
    location: CentroidResponse | None
    location_accuracy_m: float | None
    location_source: LocationSource
    submitted_at: datetime
    received_at: datetime
    extraction: SucceededExtractionResponse | StatusOnlyExtractionResponse
    joined_by_event_id: uuid.UUID
    merge_evidence: MergeEvidenceResponse | None

    @classmethod
    def from_report(cls, report: DetailReport) -> Self:
        row, view = report.row, report.extraction
        extraction: SucceededExtractionResponse | StatusOnlyExtractionResponse
        if view.status is ExtractionState.SUCCEEDED:
            extraction = SucceededExtractionResponse(
                model=view.model,
                damage_type=view.damage_type,
                severity=view.severity,
                hazards=view.hazards,
                summary=view.summary,
                people_in_danger=view.people_in_danger,
                confidence=view.confidence,
                low_confidence=view.low_confidence,
            )
        else:
            failed = view.status is ExtractionState.FAILED
            extraction = StatusOnlyExtractionResponse(status="failed" if failed else "pending")
        evidence = report.merge_evidence
        return cls(
            id=row.id,
            source=row.source,
            text=row.text,
            photo_url=f"{REPORT_PHOTO_PATH}?report_id={row.id}" if row.has_photo else None,
            location=_centroid(row.location),
            location_accuracy_m=row.location_accuracy_m,
            location_source=row.location_source,
            submitted_at=row.submitted_at,
            received_at=row.received_at,
            extraction=extraction,
            joined_by_event_id=row.added_by_event_id,
            merge_evidence=None
            if evidence is None
            else MergeEvidenceResponse.from_evidence(evidence),
        )


class IncidentEventResponse(BaseModel):
    id: uuid.UUID
    kind: EventKind
    actor: Actor
    actor_name: str | None
    created_at: datetime
    evidence: dict[str, Any]
    can_undo: bool
    undone_by_event_id: uuid.UUID | None

    @classmethod
    def from_entry(cls, entry: HistoryEntry) -> Self:
        event = entry.event
        return cls(
            id=event.id,
            kind=event.kind,
            actor=event.actor,
            actor_name=entry.actor_name,
            created_at=event.created_at,
            evidence=event.evidence,
            can_undo=entry.can_undo,
            undone_by_event_id=event.undone_by_event_id,
        )


class WorkOrderSummaryResponse(BaseModel):
    id: uuid.UUID
    status: str
    is_stale: bool
    stale_reason: str | None
    drafted_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    rejection_reason: str | None
    description_source: str
    can_draft: bool

    @classmethod
    def from_summary(cls, summary: WorkOrderSummary) -> Self:
        return cls(
            id=summary.id,
            status=summary.status,
            is_stale=summary.is_stale,
            stale_reason=summary.stale_reason,
            drafted_at=summary.drafted_at,
            decided_by=summary.decided_by,
            decided_at=summary.decided_at,
            rejection_reason=summary.rejection_reason,
            description_source=summary.description_source,
            can_draft=summary.can_draft,
        )


class IncidentDetailResponse(BaseModel):
    id: uuid.UUID
    redirected_from: uuid.UUID | None
    status: IncidentStatus
    closed_reason: ClosedReason | None
    version: int
    damage_type: DamageType | None
    priority: int | None
    priority_band: PriorityBand | None
    priority_capped: bool
    priority_reasons: list[PriorityReasonResponse]
    centroid: CentroidResponse | None
    radius_m: float | None
    location_source: LocationSource
    people_in_danger: bool
    min_confidence: float
    updated_at: datetime
    reports: list[IncidentReportResponse]
    history: list[IncidentEventResponse]
    work_order: WorkOrderSummaryResponse | None

    @classmethod
    def from_detail(cls, detail: IncidentDetail) -> Self:
        header = detail.header
        order = detail.work_order
        return cls(
            id=header.id,
            redirected_from=detail.redirected_from,
            status=header.status,
            closed_reason=header.closed_reason,
            version=header.version,
            damage_type=header.damage_type,
            priority=header.priority,
            priority_band=detail.priority_band,
            priority_capped=detail.priority_capped,
            priority_reasons=[
                PriorityReasonResponse.from_reason(r) for r in header.priority_reasons
            ],
            centroid=_centroid(header.centroid),
            radius_m=header.radius_m,
            location_source=detail.location_source,
            people_in_danger=detail.people_in_danger,
            min_confidence=detail.min_confidence,
            updated_at=header.updated_at,
            reports=[IncidentReportResponse.from_report(r) for r in detail.reports],
            history=[IncidentEventResponse.from_entry(e) for e in detail.history],
            work_order=None if order is None else WorkOrderSummaryResponse.from_summary(order),
        )


# Actions


class IncidentSummaryResponse(BaseModel):
    id: uuid.UUID
    version: int
    report_count: int
    priority: int | None

    @classmethod
    def from_summary(cls, summary: IncidentSummary) -> Self:
        return cls(
            id=summary.id,
            version=summary.version,
            report_count=summary.report_count,
            priority=summary.priority,
        )


class SplitResponse(BaseModel):
    source: IncidentSummaryResponse
    created: IncidentSummaryResponse
    merge_blocks_created: int

    @classmethod
    def from_outcome(cls, outcome: SplitOutcome) -> Self:
        return cls(
            source=IncidentSummaryResponse.from_summary(outcome.source),
            created=IncidentSummaryResponse.from_summary(outcome.created),
            merge_blocks_created=outcome.merge_blocks_created,
        )


class UndoTargetResponse(IncidentSummaryResponse):
    restored: bool


class UndoMergeResponse(BaseModel):
    source: IncidentSummaryResponse
    target: UndoTargetResponse
    report_ids_moved: list[uuid.UUID]
    report_ids_skipped: list[uuid.UUID]
    merge_blocks_created: int

    @classmethod
    def from_outcome(cls, outcome: UndoOutcome) -> Self:
        target = outcome.target
        return cls(
            source=IncidentSummaryResponse.from_summary(outcome.source),
            target=UndoTargetResponse(
                id=target.id,
                version=target.version,
                report_count=target.report_count,
                priority=target.priority,
                restored=outcome.restored,
            ),
            report_ids_moved=list(outcome.report_ids_moved),
            report_ids_skipped=list(outcome.report_ids_skipped),
            merge_blocks_created=outcome.merge_blocks_created,
        )


class IncidentStatusResponse(BaseModel):
    id: uuid.UUID
    status: IncidentStatus
    closed_reason: ClosedReason | None
    version: int

    @classmethod
    def from_outcome(cls, outcome: StatusOutcome) -> Self:
        return cls(
            id=outcome.id,
            status=outcome.status,
            closed_reason=outcome.closed_reason,
            version=outcome.version,
        )
