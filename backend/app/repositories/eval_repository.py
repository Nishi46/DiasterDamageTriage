"""Reads for Feature 9's eval runs and recorder: the final state a run measures.

Every read is scoped to one run's reports by `source` and a `client_submission_id` prefix
(`eval:<run_id>:` or `rec:<prompt_version>:`). Prefixes are matched literally: `_` and `%`
in them are escaped. Read-only: eval code writes only through intake and the worker.
"""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Float, Text, and_, cast, func, select, true
from sqlalchemy.orm import Session

from app.domain.enums import (
    DamageType,
    ExtractionErrorCode,
    ExtractionStatus,
    IncidentStatus,
    JobStatus,
    SourceType,
)
from app.domain.geo import LonLat
from app.models.incidents import Incident, IncidentReport
from app.models.queue_jobs import QueueJob
from app.models.reports import Report, ReportExtraction
from app.priority.ranking import RankKey
from app.repositories.priority_repository import PriorityRepository
from app.repositories.shared_sql import CURRENT_EXTRACTION_ORDER, geography_point

# The failed row a deferred run writes to record the calls it made; not a failed attempt.
_DEFERRED_PREFIX = f"{ExtractionErrorCode.DEFERRED}:"


@dataclass(frozen=True, slots=True)
class CurrentExtraction:
    """A report's current succeeded extraction (R13: newest `created_at`, then `id`)."""

    extraction_id: uuid.UUID
    damage_type: DamageType
    confidence: float


@dataclass(frozen=True, slots=True)
class ReportState:
    report_id: uuid.UUID
    client_submission_id: str
    content_hash: str
    received_at: datetime
    # The active link's incident, following `merged_into_id` to the survivor.
    incident_id: uuid.UUID | None
    extraction: CurrentExtraction | None


@dataclass(frozen=True, slots=True)
class RecordedExtraction:
    """What `evals record` copies into a cache line."""

    model: str
    output: dict[str, Any]
    embedding: list[float]
    embedding_model: str
    latency_ms: int | None


@dataclass(frozen=True, slots=True)
class JobState:
    status: JobStatus
    run_at: datetime
    last_error: str | None


@dataclass(frozen=True, slots=True)
class Submission:
    """A report this prefix submitted, with its job (None if it has none)."""

    report_id: uuid.UUID
    client_submission_id: str
    job: JobState | None


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


class EvalRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def _scoped(self, source: SourceType | None, id_prefix: str) -> Any:
        condition = Report.client_submission_id.startswith(id_prefix, autoescape=True)
        if source is not None:
            condition = and_(condition, Report.source == source.value)
        return condition

    def report_states(self, source: SourceType, id_prefix: str) -> list[ReportState]:
        current = (
            select(
                ReportExtraction.id,
                ReportExtraction.damage_type,
                cast(ReportExtraction.raw_output["confidence"].astext, Float).label("confidence"),
            )
            .where(
                ReportExtraction.report_id == Report.id,
                ReportExtraction.status == ExtractionStatus.SUCCEEDED.value,
            )
            .order_by(*CURRENT_EXTRACTION_ORDER)
            .limit(1)
            .lateral("current_extraction")
        )
        rows = self._session.execute(
            select(
                Report.id,
                Report.client_submission_id,
                Report.content_hash,
                Report.received_at,
                IncidentReport.incident_id,
                current.c.id.label("extraction_id"),
                current.c.damage_type,
                current.c.confidence,
            )
            .outerjoin(
                IncidentReport,
                and_(IncidentReport.report_id == Report.id, IncidentReport.deleted_at.is_(None)),
            )
            .outerjoin(current, true())
            .where(self._scoped(source, id_prefix), Report.deleted_at.is_(None))
            .order_by(Report.received_at, Report.id)
        ).all()
        survivors = self._survivors()
        return [
            ReportState(
                report_id=row.id,
                client_submission_id=row.client_submission_id,
                content_hash=row.content_hash,
                received_at=_utc(row.received_at),
                incident_id=_follow(row.incident_id, survivors),
                extraction=None
                if row.extraction_id is None
                else CurrentExtraction(
                    extraction_id=row.extraction_id,
                    damage_type=DamageType(row.damage_type),
                    confidence=float(row.confidence),
                ),
            )
            for row in rows
        ]

    def _survivors(self) -> dict[uuid.UUID, uuid.UUID]:
        rows = self._session.execute(
            select(Incident.id, Incident.merged_into_id).where(Incident.merged_into_id.is_not(None))
        )
        return {row.id: row.merged_into_id for row in rows}

    def failed_attempts(self, source: SourceType, id_prefix: str) -> dict[uuid.UUID, int]:
        """Failed extraction rows per report, leaving out the rows deferred runs write."""
        rows = self._session.execute(
            select(ReportExtraction.report_id, func.count().label("n"))
            .join(Report, Report.id == ReportExtraction.report_id)
            .where(
                self._scoped(source, id_prefix),
                ReportExtraction.status == ExtractionStatus.FAILED.value,
                ~func.coalesce(ReportExtraction.error, "").startswith(_DEFERRED_PREFIX),
            )
            .group_by(ReportExtraction.report_id)
        )
        return {row.report_id: int(row.n) for row in rows}

    def open_rank_keys(self) -> list[RankKey]:
        """Rank keys of every open incident, as the dispatcher's list would order them."""
        ids = list(
            self._session.scalars(
                select(Incident.id).where(
                    Incident.status == IncidentStatus.OPEN.value, Incident.deleted_at.is_(None)
                )
            )
        )
        return PriorityRepository(self._session).rank_keys(ids)

    def report_counts(self, incident_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, int]:
        counts = dict.fromkeys(incident_ids, 0)
        if not counts:
            return counts
        rows = self._session.execute(
            select(IncidentReport.incident_id, func.count().label("n"))
            .join(Report, Report.id == IncidentReport.report_id)
            .where(
                IncidentReport.incident_id.in_(counts),
                IncidentReport.deleted_at.is_(None),
                Report.deleted_at.is_(None),
            )
            .group_by(IncidentReport.incident_id)
        )
        counts.update({row.incident_id: int(row.n) for row in rows})
        return counts

    def centroid_distances(
        self, true_points: Mapping[uuid.UUID, LonLat]
    ) -> dict[uuid.UUID, float | None]:
        """Metres from each incident's centroid to its true point (None: no centroid).
        Incidents that don't exist are left out."""
        distances: dict[uuid.UUID, float | None] = {}
        for incident_id, point in true_points.items():
            row = self._session.execute(
                select(
                    Incident.id,
                    func.ST_Distance(Incident.centroid, geography_point(point)).label("distance"),
                ).where(Incident.id == incident_id)
            ).one_or_none()
            if row is not None:
                distances[row.id] = None if row.distance is None else float(row.distance)
        return distances

    def job_counts(self, id_prefix: str) -> dict[JobStatus, int]:
        counts = dict.fromkeys(JobStatus, 0)
        rows = self._session.execute(
            select(QueueJob.status, func.count().label("n"))
            .join(Report, QueueJob.dedupe_key == cast(Report.id, Text))
            .where(self._scoped(None, id_prefix))
            .group_by(QueueJob.status)
        )
        counts.update({JobStatus(row.status): int(row.n) for row in rows})
        return counts

    # The recorder's reads.

    def submissions(self, id_prefix: str) -> list[Submission]:
        """Reports whose submission ID starts with the prefix, oldest first, with their job."""
        rows = self._session.execute(
            select(
                Report.id,
                Report.client_submission_id,
                QueueJob.status,
                QueueJob.run_at,
                QueueJob.last_error,
            )
            .outerjoin(QueueJob, QueueJob.dedupe_key == cast(Report.id, Text))
            .where(self._scoped(None, id_prefix))
            .order_by(Report.created_at, Report.id)
        )
        return [
            Submission(
                report_id=row.id,
                client_submission_id=row.client_submission_id,
                job=None
                if row.status is None
                else JobState(JobStatus(row.status), _utc(row.run_at), row.last_error),
            )
            for row in rows
        ]

    def job_state(self, report_id: uuid.UUID) -> JobState | None:
        row = self._session.execute(
            select(QueueJob.status, QueueJob.run_at, QueueJob.last_error).where(
                QueueJob.dedupe_key == str(report_id)
            )
        ).one_or_none()
        return (
            None
            if row is None
            else JobState(JobStatus(row.status), _utc(row.run_at), row.last_error)
        )

    def recorded_extraction(
        self, report_id: uuid.UUID, prompt_version: str, embedding_model: str
    ) -> RecordedExtraction | None:
        row = self._session.execute(
            select(
                ReportExtraction.model,
                ReportExtraction.raw_output,
                ReportExtraction.embedding,
                ReportExtraction.embedding_model,
                ReportExtraction.latency_ms,
            )
            .where(
                ReportExtraction.report_id == report_id,
                ReportExtraction.status == ExtractionStatus.SUCCEEDED.value,
                ReportExtraction.prompt_version == prompt_version,
                ReportExtraction.embedding_model == embedding_model,
            )
            .order_by(*CURRENT_EXTRACTION_ORDER)
            .limit(1)
        ).one_or_none()
        if row is None or row.raw_output is None or row.embedding is None:
            return None
        return RecordedExtraction(
            model=row.model,
            output=dict(row.raw_output),
            embedding=[float(v) for v in row.embedding],
            embedding_model=row.embedding_model,
            latency_ms=row.latency_ms,
        )

    def gemini_calls_since(self, since: datetime, report_ids: Sequence[uuid.UUID]) -> int:
        """Gemini calls recorded for these reports at or after `since` (database clock)."""
        if not report_ids:
            return 0
        total = self._session.scalar(
            select(func.coalesce(func.sum(ReportExtraction.gemini_calls), 0)).where(
                ReportExtraction.report_id.in_(report_ids),
                ReportExtraction.created_at >= since,
            )
        )
        return int(total or 0)

    def now(self) -> datetime:
        """The database's clock, which job times and the budget use."""
        value = self._session.scalar(select(func.now()))
        if value is None:
            raise RuntimeError("SELECT now() returned nothing")
        return _utc(value)


def _follow(
    incident_id: uuid.UUID | None, survivors: Mapping[uuid.UUID, uuid.UUID]
) -> uuid.UUID | None:
    seen: set[uuid.UUID] = set()
    while incident_id is not None and incident_id in survivors and incident_id not in seen:
        seen.add(incident_id)
        incident_id = survivors[incident_id]
    return incident_id
