"""Reads for the incident detail page (Feature 7). Read-only; the pure builder in
`app.domain.incident_detail` decides what the rows mean.

Locations come only from the `report_effective_locations` view (contract R4), and a
report's current extraction is its newest succeeded row (`CURRENT_EXTRACTION_ORDER`, R13).
"""

import uuid
from collections.abc import Collection
from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import Text, and_, cast, func, select, true
from sqlalchemy.orm import Session, aliased

from app.domain.enums import (
    Actor,
    ClosedReason,
    DamageType,
    EventKind,
    ExtractionStatus,
    IncidentStatus,
    JobStatus,
    LocationSource,
    Severity,
    SourceType,
)
from app.domain.incident_detail import (
    ActiveLink,
    ChainStep,
    DetailEventRow,
    DetailExtractionRow,
    DetailHeader,
    DetailReportRow,
)
from app.domain.incidents import LatLon, PriorityReason
from app.models.incidents import Incident, IncidentEvent, IncidentReport
from app.models.queue_jobs import QueueJob
from app.models.reports import Report, ReportExtraction
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.repositories.shared_sql import CURRENT_EXTRACTION_ORDER, effective_locations


class IncidentDetailRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def incident(self, incident_id: uuid.UUID) -> DetailHeader | None:
        """None when the incident is missing or soft-deleted."""
        point = cast(Incident.centroid, Geometry)
        row = self._session.execute(
            select(
                Incident.id,
                Incident.status,
                Incident.closed_reason,
                Incident.version,
                Incident.damage_type,
                Incident.priority,
                Incident.priority_reasons,
                func.ST_Y(point).label("lat"),
                func.ST_X(point).label("lon"),
                Incident.radius_m,
                Incident.updated_at,
                Incident.merged_into_id,
            ).where(Incident.id == incident_id, Incident.deleted_at.is_(None))
        ).one_or_none()
        if row is None:
            return None
        return DetailHeader(
            id=row.id,
            status=IncidentStatus(row.status),
            closed_reason=None if row.closed_reason is None else ClosedReason(row.closed_reason),
            version=row.version,
            damage_type=None if row.damage_type is None else DamageType(row.damage_type),
            priority=row.priority,
            priority_reasons=tuple(
                PriorityReason(code=str(r["code"]), label=str(r["label"]), points=int(r["points"]))
                for r in row.priority_reasons
            ),
            centroid=None if row.lat is None else LatLon(lat=row.lat, lon=row.lon),
            radius_m=row.radius_m,
            updated_at=row.updated_at,
            merged_into_id=row.merged_into_id,
        )

    def chain_step(self, incident_id: uuid.UUID) -> ChainStep | None:
        """For `follow_merge_chain`: None when the incident is missing or soft-deleted."""
        row = self._session.execute(
            select(Incident.status, Incident.merged_into_id).where(
                Incident.id == incident_id, Incident.deleted_at.is_(None)
            )
        ).one_or_none()
        if row is None:
            return None
        return ChainStep(IncidentStatus(row.status), row.merged_into_id)

    def reports(self, incident_id: uuid.UUID) -> list[DetailReportRow]:
        """Active members whose report isn't soft-deleted, oldest first by `received_at`."""
        current = (
            select(
                ReportExtraction.model,
                ReportExtraction.damage_type,
                ReportExtraction.severity,
                ReportExtraction.hazards,
                ReportExtraction.raw_output,
            )
            .where(
                ReportExtraction.report_id == Report.id,
                ReportExtraction.status == ExtractionStatus.SUCCEEDED.value,
            )
            .order_by(*CURRENT_EXTRACTION_ORDER)
            .limit(1)
            .lateral("current_extraction")
        )
        point = cast(effective_locations.c.location, Geometry)
        rows = self._session.execute(
            select(
                Report.id,
                Report.source,
                Report.text,
                Report.photo_key.is_not(None).label("has_photo"),
                func.ST_Y(point).label("lat"),
                func.ST_X(point).label("lon"),
                effective_locations.c.accuracy_m,
                effective_locations.c.source.label("location_source"),
                Report.submitted_at,
                Report.received_at,
                IncidentReport.added_by_event_id,
                current.c.model,
                current.c.damage_type,
                current.c.severity,
                current.c.hazards,
                current.c.raw_output,
                QueueJob.status.label("job_status"),
            )
            .select_from(IncidentReport)
            .join(Report, Report.id == IncidentReport.report_id)
            .outerjoin(effective_locations, effective_locations.c.report_id == Report.id)
            .outerjoin(current, true())
            .outerjoin(
                QueueJob,
                and_(
                    QueueJob.topic == EXTRACT_REPORT_TOPIC,
                    QueueJob.dedupe_key == cast(Report.id, Text),
                ),
            )
            .where(
                IncidentReport.incident_id == incident_id,
                IncidentReport.deleted_at.is_(None),
                Report.deleted_at.is_(None),
            )
            .order_by(Report.received_at, Report.id)
        ).all()
        return [_report_row(row) for row in rows]

    def links(self, incident_id: uuid.UUID) -> list[ActiveLink]:
        """Every active membership, deleted reports included: what the merge manager's
        undo checks count."""
        rows = self._session.execute(
            select(IncidentReport.report_id, IncidentReport.added_by_event_id)
            .where(IncidentReport.incident_id == incident_id, IncidentReport.deleted_at.is_(None))
            .order_by(IncidentReport.report_id)
        ).all()
        return [
            ActiveLink(report_id=r.report_id, added_by_event_id=r.added_by_event_id) for r in rows
        ]

    def events(self, incident_id: uuid.UUID) -> list[DetailEventRow]:
        """Every event on the incident, newest first, with the event that reversed it."""
        reverser = aliased(IncidentEvent)
        undone_by = (
            select(reverser.id)
            .where(reverser.reverses_event_id == IncidentEvent.id)
            .order_by(reverser.created_at, reverser.id)
            .limit(1)
            .scalar_subquery()
        )
        rows = self._session.execute(
            select(
                IncidentEvent.id,
                IncidentEvent.incident_id,
                IncidentEvent.kind,
                IncidentEvent.actor,
                IncidentEvent.evidence,
                IncidentEvent.created_at,
                IncidentEvent.reverses_event_id,
                undone_by.label("undone_by_event_id"),
            )
            .where(IncidentEvent.incident_id == incident_id)
            .order_by(IncidentEvent.created_at.desc(), IncidentEvent.id.desc())
        ).all()
        return [
            DetailEventRow(
                id=row.id,
                incident_id=row.incident_id,
                kind=EventKind(row.kind),
                actor=Actor(row.actor),
                evidence=dict(row.evidence),
                created_at=row.created_at,
                reverses_event_id=row.reverses_event_id,
                undone_by_event_id=row.undone_by_event_id,
            )
            for row in rows
        ]

    def submitted_times(self, report_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, datetime]:
        """When each report was sent, for "the report sent at 14:02 (no longer here)"."""
        if not report_ids:
            return {}
        rows = self._session.execute(
            select(Report.id, Report.submitted_at).where(
                Report.id.in_(report_ids), Report.deleted_at.is_(None)
            )
        ).all()
        return {row.id: row.submitted_at for row in rows}


def _report_row(row: Any) -> DetailReportRow:
    extraction = None
    if row.model is not None:
        output: dict[str, Any] = row.raw_output or {}
        confidence = output.get("confidence")
        extraction = DetailExtractionRow(
            model=row.model,
            damage_type=None if row.damage_type is None else DamageType(row.damage_type),
            severity=None if row.severity is None else Severity(row.severity),
            hazards=dict(row.hazards),
            summary=output.get("summary"),
            people_in_danger=output.get("people_in_danger") is True,
            confidence=float(confidence) if isinstance(confidence, int | float) else None,
        )
    return DetailReportRow(
        id=row.id,
        source=SourceType(row.source),
        text=row.text,
        has_photo=bool(row.has_photo),
        location=None if row.lat is None else LatLon(lat=row.lat, lon=row.lon),
        location_accuracy_m=None if row.lat is None else row.accuracy_m,
        location_source=LocationSource(row.location_source or LocationSource.NONE.value),
        submitted_at=row.submitted_at,
        received_at=row.received_at,
        added_by_event_id=row.added_by_event_id,
        extraction=extraction,
        job_status=None if row.job_status is None else JobStatus(row.job_status),
    )
