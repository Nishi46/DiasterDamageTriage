import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.domain.enums import DamageType, ExtractionStatus, JobStatus
from app.domain.report_status import (
    ReportStatus,
    ReportStatusResult,
    StatusFacts,
    derive_report_status,
)
from app.models.queue_jobs import QueueJob
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.repositories.report_repository import ReportRepository
from tests.factories import make_extraction, make_report

REPORT_ID = uuid.uuid4()


def facts(**overrides: object) -> StatusFacts:
    fields: dict[str, object] = {
        "report_id": REPORT_ID,
        "job_status": JobStatus.PENDING,
        "extraction_succeeded": False,
        "damage_type": None,
        "people_in_danger": None,
    }
    fields.update(overrides)
    return StatusFacts(**fields)  # type: ignore[arg-type]


# --- derive_report_status (pure) ---


@pytest.mark.parametrize("job", [JobStatus.PENDING, JobStatus.PROCESSING, None])
def test_pending_processing_or_missing_job_is_received(job: JobStatus | None) -> None:
    assert derive_report_status(facts(job_status=job)) == ReportStatusResult(
        ReportStatus.RECEIVED, None, None
    )


def test_a_succeeded_extraction_is_processed() -> None:
    result = derive_report_status(
        facts(
            job_status=JobStatus.DONE,
            extraction_succeeded=True,
            damage_type=DamageType.FLOODING,
            people_in_danger=True,
        )
    )
    assert result == ReportStatusResult(ReportStatus.PROCESSED, True, DamageType.FLOODING)


def test_a_succeeded_extraction_wins_even_over_a_failed_job() -> None:
    result = derive_report_status(
        facts(job_status=JobStatus.FAILED, extraction_succeeded=True, people_in_danger=False)
    )
    assert result.status is ReportStatus.PROCESSED


@pytest.mark.parametrize("job", [JobStatus.FAILED, JobStatus.DONE])
def test_failed_or_done_without_extraction_is_failed(job: JobStatus) -> None:
    assert derive_report_status(facts(job_status=job)).status is ReportStatus.FAILED


def test_processed_with_missing_people_in_danger_is_false() -> None:
    result = derive_report_status(facts(extraction_succeeded=True, people_in_danger=None))
    assert result.people_in_danger is False


# --- status_facts (database) ---


def add_job(session: Session, report_id: uuid.UUID, status: JobStatus) -> None:
    session.add(
        QueueJob(
            topic=EXTRACT_REPORT_TOPIC,
            payload={"report_id": str(report_id)},
            dedupe_key=str(report_id),
            status=status,
            max_attempts=5,
        )
    )


def test_unknown_id_gives_none(session: Session) -> None:
    assert ReportRepository(session).status_facts("nope") is None


def test_report_with_pending_job(session: Session) -> None:
    report = make_report()
    session.add(report)
    session.flush()
    add_job(session, report.id, JobStatus.PENDING)
    session.commit()

    result = ReportRepository(session).status_facts(report.client_submission_id)

    assert result == StatusFacts(
        report_id=report.id,
        job_status=JobStatus.PENDING,
        extraction_succeeded=False,
        damage_type=None,
        people_in_danger=None,
    )


def test_newest_succeeded_extraction_is_used(session: Session) -> None:
    report = make_report()
    session.add(report)
    session.flush()
    add_job(session, report.id, JobStatus.DONE)
    now = datetime.now(UTC)
    session.add(
        make_extraction(
            report.id,
            damage_type="fallen_tree",
            raw_output={"people_in_danger": False},
            created_at=now - timedelta(minutes=5),
            prompt_version="v0",
        )
    )
    session.add(
        make_extraction(
            report.id,
            damage_type="flooding",
            raw_output={"people_in_danger": True},
            created_at=now - timedelta(minutes=2),
        )
    )
    # A newer failed run must not hide the succeeded one.
    session.add(
        make_extraction(
            report.id,
            status=ExtractionStatus.FAILED,
            damage_type=None,
            embedding=None,
            embedding_model=None,
            error="INVALID_OUTPUT",
            created_at=now,
        )
    )
    session.commit()

    result = ReportRepository(session).status_facts(report.client_submission_id)

    assert result is not None
    assert result.extraction_succeeded is True
    assert result.damage_type is DamageType.FLOODING
    assert result.people_in_danger is True
    assert derive_report_status(result).status is ReportStatus.PROCESSED


def test_people_in_danger_missing_from_raw_output(session: Session) -> None:
    report = make_report()
    session.add(report)
    session.flush()
    session.add(make_extraction(report.id, raw_output={"summary": "x"}))
    session.commit()

    result = ReportRepository(session).status_facts(report.client_submission_id)

    assert result is not None
    assert result.job_status is None
    assert result.people_in_danger is None
    assert derive_report_status(result).people_in_danger is False


def test_failed_job_without_extraction(session: Session) -> None:
    report = make_report()
    session.add(report)
    session.flush()
    add_job(session, report.id, JobStatus.FAILED)
    session.commit()

    result = ReportRepository(session).status_facts(report.client_submission_id)

    assert result is not None
    assert derive_report_status(result).status is ReportStatus.FAILED
