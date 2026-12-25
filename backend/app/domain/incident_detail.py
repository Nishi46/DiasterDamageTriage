"""The dispatcher's incident detail (Feature 7): pure types and the rules that build it.

The repository reads rows; everything here decides what they mean: which extraction state
a report is in, why a report joined, whether a merge can still be undone, and where a
merged incident's link should go. No database access (`tests/test_layer_imports.py`).
"""

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, Final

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
from app.domain.incidents import LatLon, PriorityBand, PriorityReason, is_capped, priority_band
from app.domain.placement import is_low_confidence

# A link to a merged incident follows `merged_into_id` at most this many times. Merges only
# ever point at an open incident, so a longer chain means the data is broken.
MAX_MERGE_CHAIN_STEPS: Final = 10


# Rows the repository reads


@dataclass(frozen=True, slots=True)
class DetailExtractionRow:
    """A report's current extraction: its newest succeeded row (R13 order)."""

    model: str
    damage_type: DamageType | None
    severity: Severity | None
    hazards: dict[str, Any]
    summary: str | None
    people_in_danger: bool
    confidence: float | None


@dataclass(frozen=True, slots=True)
class DetailReportRow:
    """An active member whose report isn't soft-deleted; location from the view (R4)."""

    id: uuid.UUID
    source: SourceType
    text: str | None
    has_photo: bool
    location: LatLon | None
    location_accuracy_m: float | None
    location_source: LocationSource
    submitted_at: datetime
    received_at: datetime
    added_by_event_id: uuid.UUID
    extraction: DetailExtractionRow | None
    job_status: JobStatus | None


@dataclass(frozen=True, slots=True)
class ActiveLink:
    """Every active membership, deleted reports included, as the merge manager counts them."""

    report_id: uuid.UUID
    added_by_event_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class DetailEventRow:
    id: uuid.UUID
    incident_id: uuid.UUID
    kind: EventKind
    actor: Actor
    evidence: dict[str, Any]
    created_at: datetime
    reverses_event_id: uuid.UUID | None
    undone_by_event_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class DetailHeader:
    id: uuid.UUID
    status: IncidentStatus
    closed_reason: ClosedReason | None
    version: int
    damage_type: DamageType | None
    priority: int | None
    priority_reasons: tuple[PriorityReason, ...]
    centroid: LatLon | None
    radius_m: float | None
    updated_at: datetime
    merged_into_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class WorkOrderSummary:
    """The incident page's work order slot. Feature 8 fills it; None until then."""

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


@dataclass(frozen=True, slots=True)
class IncidentSummary:
    """One side of a split or undo, as the action responses show it."""

    id: uuid.UUID
    version: int
    report_count: int
    priority: int | None


# What the detail shows


class ExtractionState(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PENDING = "pending"


@dataclass(frozen=True, slots=True)
class ExtractionView:
    status: ExtractionState
    model: str | None = None
    damage_type: DamageType | None = None
    severity: Severity | None = None
    hazards: dict[str, Any] = field(default_factory=dict)
    summary: str | None = None
    people_in_danger: bool = False
    confidence: float | None = None
    low_confidence: bool = False


@dataclass(frozen=True, slots=True)
class MergeEvidence:
    """Why a report joined: the matched report, or the incident that was absorbed."""

    matched_report_id: uuid.UUID | None
    matched_report_submitted_at: datetime | None
    distance_m: float | None
    similarity: float | None
    time_gap_s: float | None
    absorbed_incident_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class DetailReport:
    row: DetailReportRow
    extraction: ExtractionView
    merge_evidence: MergeEvidence | None


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    event: DetailEventRow
    actor_name: str | None
    can_undo: bool


@dataclass(frozen=True, slots=True)
class IncidentDetail:
    header: DetailHeader
    redirected_from: uuid.UUID | None
    priority_band: PriorityBand | None
    priority_capped: bool
    location_source: LocationSource
    people_in_danger: bool
    min_confidence: float
    reports: list[DetailReport]
    history: list[HistoryEntry]
    work_order: WorkOrderSummary | None


# Rules


def extraction_view(report: DetailReportRow, min_confidence: float) -> ExtractionView:
    current = report.extraction
    if current is not None:
        return ExtractionView(
            status=ExtractionState.SUCCEEDED,
            model=current.model,
            damage_type=current.damage_type,
            severity=current.severity,
            hazards=current.hazards,
            summary=current.summary,
            people_in_danger=current.people_in_danger,
            confidence=current.confidence,
            # The merge engine treats a missing confidence as untrusted too.
            low_confidence=current.confidence is None
            or is_low_confidence(current.confidence, min_confidence),
        )
    # A job that finished without a succeeded extraction failed (as `derive_report_status`).
    if report.job_status in (JobStatus.FAILED, JobStatus.DONE):
        return ExtractionView(status=ExtractionState.FAILED)
    return ExtractionView(status=ExtractionState.PENDING)


def _uuid_or_none(value: Any) -> uuid.UUID | None:
    return uuid.UUID(value) if isinstance(value, str) else None


def _number_or_none(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def merge_evidence_for(
    report: DetailReportRow,
    events_by_id: Mapping[uuid.UUID, DetailEventRow],
    matched_times: Mapping[uuid.UUID, datetime],
) -> MergeEvidence | None:
    """None unless the report joined through a merge event; `create` and `undo` joins are
    explained by the history instead."""
    joined = events_by_id.get(report.added_by_event_id)
    if joined is None or joined.kind is not EventKind.MERGE:
        return None
    evidence = joined.evidence
    matched = _uuid_or_none(evidence.get("matched_report_id"))
    return MergeEvidence(
        matched_report_id=matched,
        matched_report_submitted_at=None if matched is None else matched_times.get(matched),
        distance_m=_number_or_none(evidence.get("distance_m")),
        similarity=_number_or_none(evidence.get("similarity")),
        time_gap_s=_number_or_none(evidence.get("time_gap_s")),
        absorbed_incident_id=_uuid_or_none(evidence.get("absorbed_incident_id")),
    )


def can_undo(
    event: DetailEventRow,
    incident_id: uuid.UUID,
    status: IncidentStatus,
    links: Sequence[ActiveLink],
) -> bool:
    """True only when `SpatialMergeManager.undo` would succeed, so a shown button can fail
    only through a race. Mirrors, in order: `_undoable` (a merge on this incident, not the
    absorbed half), `INCIDENT_CLOSED`/`INCIDENT_NOT_OPEN`, `ALREADY_UNDONE`,
    `NOTHING_TO_UNDO` and `SPLIT_WOULD_EMPTY_INCIDENT`. The manager's last check, that an
    absorbed incident is still merged into this one, always holds: a merged incident can't
    be closed, reopened, split or merged again."""
    absorbed = event.evidence.get("absorbed_incident_id")
    if (
        event.kind is not EventKind.MERGE
        or event.incident_id != incident_id
        or absorbed == str(incident_id)
    ):
        return False
    if status is not IncidentStatus.OPEN or event.undone_by_event_id is not None:
        return False
    brought_in = [link for link in links if link.added_by_event_id == event.id]
    return bool(brought_in) and len(brought_in) < len(links)


def people_in_danger(reports: Sequence[DetailReportRow]) -> bool:
    """Any active report's current extraction says so, low confidence included (R13)."""
    return any(r.extraction is not None and r.extraction.people_in_danger for r in reports)


def location_source(reports: Sequence[DetailReportRow], centroid: LatLon | None) -> LocationSource:
    """The most precise located member's source, as the list shows it."""
    if centroid is None:
        return LocationSource.NONE
    located = [r for r in reports if r.location is not None]
    if not located:
        return LocationSource.NONE
    best = min(
        located,
        key=lambda r: (r.location_accuracy_m is None, r.location_accuracy_m or 0.0),
    )
    return best.location_source


def _actor_name(event: DetailEventRow) -> str | None:
    name = event.evidence.get("actor_name")
    return name if isinstance(name, str) else None


def build_detail(
    *,
    header: DetailHeader,
    redirected_from: uuid.UUID | None,
    reports: Sequence[DetailReportRow],
    links: Sequence[ActiveLink],
    events: Sequence[DetailEventRow],
    matched_times: Mapping[uuid.UUID, datetime],
    min_confidence: float,
    max_score: int,
    work_order: WorkOrderSummary | None,
) -> IncidentDetail:
    """`reports` oldest first and `events` newest first, as the repository returns them."""
    events_by_id = {e.id: e for e in events}
    return IncidentDetail(
        header=header,
        redirected_from=redirected_from,
        priority_band=priority_band(header.priority),
        priority_capped=is_capped(header.priority_reasons, max_score),
        location_source=location_source(reports, header.centroid),
        people_in_danger=people_in_danger(reports),
        min_confidence=min_confidence,
        reports=[
            DetailReport(
                row=r,
                extraction=extraction_view(r, min_confidence),
                merge_evidence=merge_evidence_for(r, events_by_id, matched_times),
            )
            for r in reports
        ],
        history=[
            HistoryEntry(
                event=e,
                actor_name=_actor_name(e),
                can_undo=can_undo(e, header.id, header.status, links),
            )
            for e in events
        ],
        work_order=work_order,
    )


# Merge chains


@dataclass(frozen=True, slots=True)
class ChainStep:
    status: IncidentStatus
    merged_into_id: uuid.UUID | None


class MergeChainInvalid(Exception):
    """A chain that loops, runs past `MAX_MERGE_CHAIN_STEPS`, or names no target."""

    def __init__(self, chain: list[uuid.UUID]) -> None:
        super().__init__(f"Invalid merge chain: {' -> '.join(str(i) for i in chain)}")
        self.chain = chain


def follow_merge_chain(
    start_id: uuid.UUID,
    lookup: Callable[[uuid.UUID], ChainStep | None],
    max_steps: int = MAX_MERGE_CHAIN_STEPS,
) -> tuple[uuid.UUID, uuid.UUID | None]:
    """Returns `(survivor_id, redirected_from)`; `redirected_from` is None when `start_id`
    isn't merged. A missing or soft-deleted incident on the way raises `LookupError`."""
    chain = [start_id]
    current = start_id
    while True:
        step = lookup(current)
        if step is None:
            raise LookupError(f"No incident {current}")
        if step.status is not IncidentStatus.MERGED:
            return current, None if current == start_id else start_id
        target = step.merged_into_id
        if target is None or target in chain or len(chain) > max_steps:
            raise MergeChainInvalid([*chain, *([] if target is None else [target])])
        chain.append(target)
        current = target
