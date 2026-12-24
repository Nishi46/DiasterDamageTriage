"""Reads and locks for ranking (Feature 6). Never commits: the caller owns the transaction.

Every query works on a batch of incident IDs, so one placement or one `recompute` chunk
costs a fixed number of round trips. Priority writes go through
`IncidentRepository.set_priority`.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, func, select, true
from sqlalchemy.orm import Session

from app.domain.enums import DamageType, ExtractionStatus, IncidentStatus
from app.extraction.schema import ExtractionOutput
from app.models.incidents import Incident, IncidentReport
from app.models.reports import Report, ReportExtraction
from app.priority.facts import MemberFacts
from app.priority.ranking import RankKey
from app.repositories.shared_sql import CURRENT_EXTRACTION_ORDER


@dataclass(frozen=True, slots=True)
class StoredPriority:
    damage_type: DamageType | None
    priority: int | None
    reasons: list[dict[str, Any]]


def _is_open() -> Any:
    return and_(Incident.status == IncidentStatus.OPEN.value, Incident.deleted_at.is_(None))


class PriorityRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def open_incidents(self, incident_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, StoredPriority]:
        if not incident_ids:
            return {}
        rows = self._session.execute(
            select(
                Incident.id, Incident.damage_type, Incident.priority, Incident.priority_reasons
            ).where(Incident.id.in_(incident_ids), _is_open())
        )
        return {
            row.id: StoredPriority(
                damage_type=DamageType(row.damage_type) if row.damage_type else None,
                priority=row.priority,
                reasons=list(row.priority_reasons),
            )
            for row in rows
        }

    def member_facts(self, incident_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, list[MemberFacts]]:
        """Each incident's active, undeleted members with their current extraction's output
        (None when no extraction has succeeded). Every requested ID is a key."""
        grouped: dict[uuid.UUID, list[MemberFacts]] = {i: [] for i in incident_ids}
        if not incident_ids:
            return grouped
        current = (
            select(ReportExtraction.raw_output)
            .where(
                ReportExtraction.report_id == Report.id,
                ReportExtraction.status == ExtractionStatus.SUCCEEDED.value,
            )
            .order_by(*CURRENT_EXTRACTION_ORDER)
            .limit(1)
            .lateral("current_extraction")
        )
        rows = self._session.execute(
            select(IncidentReport.incident_id, Report.id.label("report_id"), current.c.raw_output)
            .select_from(IncidentReport)
            .join(Report, Report.id == IncidentReport.report_id)
            .outerjoin(current, true())
            .where(
                IncidentReport.incident_id.in_(incident_ids),
                IncidentReport.deleted_at.is_(None),
                Report.deleted_at.is_(None),
            )
            .order_by(IncidentReport.incident_id, Report.received_at, Report.id)
        )
        for row in rows:
            output = (
                ExtractionOutput.model_validate(row.raw_output)
                if row.raw_output is not None
                else None
            )
            grouped[row.incident_id].append(MemberFacts(report_id=row.report_id, output=output))
        return grouped

    def lock_open(self, incident_ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
        """Row locks in ascending ID order (contract R1); returns the IDs still open."""
        if not incident_ids:
            return []
        locked: list[uuid.UUID] = list(
            self._session.scalars(
                select(Incident.id)
                .where(Incident.id.in_(incident_ids), _is_open())
                .order_by(Incident.id)
                .with_for_update()
            )
        )
        return locked

    def open_incident_ids_after(self, after_id: uuid.UUID | None, limit: int) -> list[uuid.UUID]:
        query = select(Incident.id).where(_is_open()).order_by(Incident.id).limit(limit)
        if after_id is not None:
            query = query.where(Incident.id > after_id)
        return list(self._session.scalars(query))

    def rank_keys(self, incident_ids: Sequence[uuid.UUID]) -> list[RankKey]:
        if not incident_ids:
            return []
        oldest_received = (
            select(func.min(Report.received_at))
            .select_from(IncidentReport)
            .join(Report, Report.id == IncidentReport.report_id)
            .where(
                IncidentReport.incident_id == Incident.id,
                IncidentReport.deleted_at.is_(None),
                Report.deleted_at.is_(None),
            )
            .scalar_subquery()
        )
        rows = self._session.execute(
            select(Incident.id, Incident.priority, oldest_received.label("oldest")).where(
                Incident.id.in_(incident_ids)
            )
        )
        return [
            RankKey(incident_id=row.id, priority=row.priority, oldest_received_at=row.oldest)
            for row in rows
        ]
