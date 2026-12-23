"""What the confirmation screen is told about a report (intake requirement 12)."""

import uuid
from dataclasses import dataclass
from enum import StrEnum

from app.domain.enums import DamageType, JobStatus


class ReportStatus(StrEnum):
    RECEIVED = "received"
    PROCESSED = "processed"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class StatusFacts:
    report_id: uuid.UUID
    job_status: JobStatus | None
    extraction_succeeded: bool
    damage_type: DamageType | None
    people_in_danger: bool | None


@dataclass(frozen=True, slots=True)
class ReportStatusResult:
    status: ReportStatus
    people_in_danger: bool | None
    damage_type: DamageType | None


def derive_report_status(facts: StatusFacts) -> ReportStatusResult:
    if facts.extraction_succeeded:
        return ReportStatusResult(
            ReportStatus.PROCESSED, bool(facts.people_in_danger), facts.damage_type
        )
    # A job that finished without a succeeded extraction counts as failed (plan decision).
    if facts.job_status in (JobStatus.FAILED, JobStatus.DONE):
        return ReportStatusResult(ReportStatus.FAILED, None, None)
    return ReportStatusResult(ReportStatus.RECEIVED, None, None)
