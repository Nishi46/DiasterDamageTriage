"""Reports table access for intake. Never commits: the manager owns the transaction."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Row, Text, and_, cast, insert, literal, select, true
from sqlalchemy.orm import Session

from app.domain.enums import DamageType, ExtractionStatus, JobStatus, LocationSource
from app.domain.intake import NewReport, ReportReceipt
from app.domain.report_status import StatusFacts
from app.models.queue_jobs import QueueJob
from app.models.reports import Report, ReportExtraction
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.repositories.shared_sql import CURRENT_EXTRACTION_ORDER, geography_point

_RECEIPT_COLUMNS = (
    Report.id,
    Report.client_submission_id,
    Report.location_source,
    Report.created_at,
)


def _receipt(row: Row[uuid.UUID, str, str, datetime]) -> ReportReceipt:
    report_id, client_submission_id, location_source, created_at = row
    return ReportReceipt(
        report_id=report_id,
        client_submission_id=client_submission_id,
        location_source=LocationSource(location_source),
        created_at=created_at,
    )


class ReportRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def insert(self, report: NewReport) -> ReportReceipt:
        values: dict[str, object] = {
            "id": report.id,
            "client_submission_id": report.client_submission_id,
            "source": report.source.value,
            "text": report.text,
            "photo_key": report.photo_key,
            "location_accuracy_m": report.accuracy_m,
            "location_source": report.location_source.value,
            "content_hash": report.content_hash,
            "photo_taken_at": report.photo_taken_at,
            "submitted_at": report.submitted_at,
        }
        if report.point is not None:
            values["location"] = geography_point(report.point)
        if report.received_at is not None:
            values["received_at"] = report.received_at
        row = self._session.execute(
            insert(Report).values(**values).returning(*_RECEIPT_COLUMNS)
        ).one()
        return _receipt(row)

    def by_client_submission_id(self, client_submission_id: str) -> ReportReceipt | None:
        row = self._session.execute(
            select(*_RECEIPT_COLUMNS).where(
                Report.client_submission_id == client_submission_id,
                Report.deleted_at.is_(None),
            )
        ).one_or_none()
        return None if row is None else _receipt(row)

    def photo_key(self, report_id: uuid.UUID) -> str | None:
        """None for a missing, soft-deleted or photo-less report."""
        key: str | None = self._session.execute(
            select(Report.photo_key).where(Report.id == report_id, Report.deleted_at.is_(None))
        ).scalar_one_or_none()
        return key

    def status_facts(self, client_submission_id: str) -> StatusFacts | None:
        """Report ID, its extraction job's status and its newest succeeded extraction."""
        report = (
            select(Report.id)
            .where(
                Report.client_submission_id == client_submission_id,
                Report.deleted_at.is_(None),
            )
            .cte("report")
        )
        newest_succeeded = (
            select(
                literal(True).label("found"),
                ReportExtraction.damage_type,
                cast(ReportExtraction.raw_output["people_in_danger"].astext, Boolean).label(
                    "people_in_danger"
                ),
            )
            .where(
                ReportExtraction.report_id == report.c.id,
                ReportExtraction.status == ExtractionStatus.SUCCEEDED,
            )
            .order_by(*CURRENT_EXTRACTION_ORDER)
            .limit(1)
            .lateral("extraction")
        )
        row = self._session.execute(
            select(
                report.c.id,
                QueueJob.status,
                newest_succeeded.c.found,
                newest_succeeded.c.damage_type,
                newest_succeeded.c.people_in_danger,
            )
            .select_from(report)
            .outerjoin(
                QueueJob,
                and_(
                    QueueJob.topic == EXTRACT_REPORT_TOPIC,
                    QueueJob.dedupe_key == cast(report.c.id, Text),
                ),
            )
            .outerjoin(newest_succeeded, true())
        ).one_or_none()
        if row is None:
            return None
        report_id, job_status, found, damage_type, people_in_danger = row
        return StatusFacts(
            report_id=report_id,
            job_status=None if job_status is None else JobStatus(job_status),
            extraction_succeeded=bool(found),
            damage_type=None if damage_type is None else DamageType(damage_type),
            people_in_danger=people_in_danger,
        )
