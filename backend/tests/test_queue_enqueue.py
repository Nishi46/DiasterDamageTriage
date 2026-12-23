import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import JobStatus
from app.models.queue_jobs import QueueJob
from app.models.reports import Report
from app.queue.postgres import PostgresQueue
from tests.factories import make_report

TOPIC = "extract_report"


@pytest.fixture
def queue(session_factory: sessionmaker[Session]) -> PostgresQueue:
    return PostgresQueue(session_factory, Settings(_env_file=None, queue_max_attempts=7))


def test_enqueue_creates_pending_job_with_settings_max_attempts(
    queue: PostgresQueue, session: Session
) -> None:
    job_id = queue.enqueue(session, TOPIC, {"report_id": "r1"}, dedupe_key="r1")
    session.commit()

    job = session.get_one(QueueJob, job_id)
    assert job.topic == TOPIC
    assert job.payload == {"report_id": "r1"}
    assert job.dedupe_key == "r1"
    assert job.status == JobStatus.PENDING
    assert job.attempts == 0
    assert job.max_attempts == 7
    assert job.locked_by is None
    assert job.locked_until is None


def test_duplicate_dedupe_key_returns_existing_id_and_adds_nothing(
    queue: PostgresQueue, session: Session
) -> None:
    first = queue.enqueue(session, TOPIC, {"attempt": 1}, dedupe_key="r1")
    session.commit()

    second = queue.enqueue(session, TOPIC, {"attempt": 2}, dedupe_key="r1")
    session.commit()

    assert second == first
    assert session.scalar(select(func.count()).select_from(QueueJob)) == 1
    assert session.get_one(QueueJob, first).payload == {"attempt": 1}


def test_same_dedupe_key_on_another_topic_is_a_separate_job(
    queue: PostgresQueue, session: Session
) -> None:
    first = queue.enqueue(session, TOPIC, {}, dedupe_key="r1")
    second = queue.enqueue(session, "other_topic", {}, dedupe_key="r1")
    session.commit()

    assert first != second


def test_report_and_job_commit_together(
    queue: PostgresQueue, session: Session, session_factory: sessionmaker[Session]
) -> None:
    report = make_report()
    session.add(report)
    session.flush()
    job_id = queue.enqueue(session, TOPIC, {"report_id": str(report.id)}, str(report.id))

    with session_factory() as other:
        assert other.get(QueueJob, job_id) is None, "job visible before commit"

    session.commit()

    with session_factory() as other:
        assert other.get(Report, report.id) is not None
        assert other.get(QueueJob, job_id) is not None


def test_rollback_leaves_neither_report_nor_job(
    queue: PostgresQueue, session: Session, session_factory: sessionmaker[Session]
) -> None:
    report = make_report()
    session.add(report)
    session.flush()
    report_id = report.id
    queue.enqueue(session, TOPIC, {"report_id": str(report_id)}, str(report_id))

    session.rollback()

    with session_factory() as other:
        assert other.get(Report, report_id) is None
        assert other.scalar(select(func.count()).select_from(QueueJob)) == 0


def test_enqueue_returns_uuid(queue: PostgresQueue, session: Session) -> None:
    assert isinstance(queue.enqueue(session, TOPIC, {}, "k"), uuid.UUID)
