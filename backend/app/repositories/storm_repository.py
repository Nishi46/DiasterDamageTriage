"""Reads for the storm replay's checks (Feature 9, task 21).

Every query is scoped to one run's reports by a `client_submission_id` prefix
(`sim:<run_id>:`), matched literally: `_` and `%` in it are escaped. Read-only: the storm
writes only through intake and the worker. The pure `app.storm.checks` judges what these
return, so the result types live in the pure `app.storm.types`.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Text, and_, cast, func, select
from sqlalchemy.orm import Session

from app.domain.enums import EventKind, JobStatus
from app.models.incidents import IncidentEvent, IncidentReport
from app.models.queue_jobs import QueueJob
from app.models.reports import Report
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.storm.types import DuplicateFindings, FailedJob, LostReport, StormRepoResults

# The events that place a report; each names it in `evidence.report_id`. An absorbed
# incident's merge events carry `moved_report_ids` instead, so they never match.
_PLACEMENT_KINDS = (EventKind.CREATE.value, EventKind.MERGE.value)


@dataclass(frozen=True, slots=True)
class QueueDepth:
    pending: int
    processing: int

    @property
    def total(self) -> int:
        return self.pending + self.processing


class StormRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    @staticmethod
    def _scoped(id_prefix: str) -> Any:
        return and_(
            Report.client_submission_id.startswith(id_prefix, autoescape=True),
            Report.deleted_at.is_(None),
        )

    def _report_keys(self, id_prefix: str) -> Any:
        """The run's report IDs as text: the queue's `dedupe_key` and `evidence.report_id`."""
        return select(cast(Report.id, Text)).where(self._scoped(id_prefix))

    def results(self, id_prefix: str) -> StormRepoResults:
        return StormRepoResults(
            stored_report_ids=self.stored_report_ids(id_prefix),
            lost=tuple(self.lost(id_prefix)),
            duplicates=self.duplicates(id_prefix),
            failed=tuple(self.failed(id_prefix)),
        )

    def stored_report_ids(self, id_prefix: str) -> frozenset[uuid.UUID]:
        return frozenset(self._session.scalars(select(Report.id).where(self._scoped(id_prefix))))

    def lost(self, id_prefix: str) -> list[LostReport]:
        """Reports without exactly one `done` extraction job and exactly one active link."""
        jobs = (
            select(
                QueueJob.dedupe_key,
                func.count().filter(QueueJob.status == JobStatus.DONE.value).label("done_jobs"),
                func.array_agg(QueueJob.status, order_by=(QueueJob.created_at, QueueJob.id)).label(
                    "statuses"
                ),
            )
            .where(QueueJob.topic == EXTRACT_REPORT_TOPIC)
            .group_by(QueueJob.dedupe_key)
            .subquery()
        )
        links = (
            select(IncidentReport.report_id, func.count().label("active_links"))
            .where(IncidentReport.deleted_at.is_(None))
            .group_by(IncidentReport.report_id)
            .subquery()
        )
        done_jobs = func.coalesce(jobs.c.done_jobs, 0)
        active_links = func.coalesce(links.c.active_links, 0)
        rows = self._session.execute(
            select(
                Report.id,
                Report.client_submission_id,
                done_jobs.label("done_jobs"),
                active_links.label("active_links"),
                jobs.c.statuses,
            )
            .outerjoin(jobs, jobs.c.dedupe_key == cast(Report.id, Text))
            .outerjoin(links, links.c.report_id == Report.id)
            .where(self._scoped(id_prefix), (done_jobs != 1) | (active_links != 1))
            .order_by(Report.created_at, Report.id)
        )
        return [
            LostReport(
                report_id=row.id,
                client_submission_id=row.client_submission_id,
                done_jobs=int(row.done_jobs),
                active_links=int(row.active_links),
                job_statuses=tuple(row.statuses or ()),
            )
            for row in rows
        ]

    def duplicates(self, id_prefix: str) -> DuplicateFindings:
        keys = self._report_keys(id_prefix)
        many_jobs = self._session.scalars(
            select(QueueJob.dedupe_key)
            .where(QueueJob.topic == EXTRACT_REPORT_TOPIC, QueueJob.dedupe_key.in_(keys))
            .group_by(QueueJob.dedupe_key)
            .having(func.count() > 1)
            .order_by(QueueJob.dedupe_key)
        )
        many_links = self._session.scalars(
            select(IncidentReport.report_id)
            .join(Report, Report.id == IncidentReport.report_id)
            .where(self._scoped(id_prefix), IncidentReport.deleted_at.is_(None))
            .group_by(IncidentReport.report_id)
            .having(func.count() > 1)
            .order_by(IncidentReport.report_id)
        )
        placed = IncidentEvent.evidence["report_id"].astext
        many_placements = self._session.scalars(
            select(placed)
            .where(IncidentEvent.kind.in_(_PLACEMENT_KINDS), placed.in_(keys))
            .group_by(placed)
            .having(func.count() > 1)
            .order_by(placed)
        )
        return DuplicateFindings(
            dedupe_keys_with_many_jobs=tuple(many_jobs),
            reports_with_many_links=tuple(many_links),
            reports_with_many_placements=tuple(uuid.UUID(value) for value in many_placements),
        )

    def failed(self, id_prefix: str) -> list[FailedJob]:
        """Failed jobs, with their report's content hash (a cache miss is named by it)."""
        rows = self._session.execute(
            select(Report.id, Report.content_hash, QueueJob.last_error)
            .join(QueueJob, QueueJob.dedupe_key == cast(Report.id, Text))
            .where(self._scoped(id_prefix), QueueJob.status == JobStatus.FAILED.value)
            .order_by(QueueJob.created_at, QueueJob.id)
        )
        return [
            FailedJob(report_id=row.id, content_hash=row.content_hash, error=row.last_error)
            for row in rows
        ]

    def latencies(self, id_prefix: str) -> list[float]:
        """Seconds from each placed report's `created_at` to its first link's, both on the
        database clock. Unplaced reports are left out (they are lost, not slow)."""
        first_link = func.min(IncidentReport.created_at)
        rows = self._session.scalars(
            select(func.extract("epoch", first_link - Report.created_at))
            .join(IncidentReport, IncidentReport.report_id == Report.id)
            .where(self._scoped(id_prefix))
            .group_by(Report.id, Report.created_at)
        )
        return [float(value) for value in rows]

    def queue_depth(self, id_prefix: str) -> QueueDepth:
        rows = self._session.execute(
            select(QueueJob.status, func.count().label("n"))
            .where(
                QueueJob.dedupe_key.in_(self._report_keys(id_prefix)),
                QueueJob.status.in_((JobStatus.PENDING.value, JobStatus.PROCESSING.value)),
            )
            .group_by(QueueJob.status)
        )
        counts = {row.status: int(row.n) for row in rows}
        return QueueDepth(
            pending=counts.get(JobStatus.PENDING.value, 0),
            processing=counts.get(JobStatus.PROCESSING.value, 0),
        )

    def jobs_held(self, id_prefix: str, worker_id: str) -> int:
        """The run's jobs that `worker_id` has claimed and not settled yet."""
        count = self._session.scalar(
            select(func.count()).where(
                QueueJob.dedupe_key.in_(self._report_keys(id_prefix)),
                QueueJob.status == JobStatus.PROCESSING.value,
                QueueJob.locked_by == worker_id,
            )
        )
        return int(count or 0)
