"""A crash on the last attempt must still leave the report on the dispatcher's map."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import JobStatus
from app.domain.placement import PlacementResult
from app.models.incidents import Incident, IncidentReport
from app.models.queue_jobs import QueueJob
from app.queue.postgres import PostgresQueue
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.worker.handlers import ExtractReportHandler
from app.worker.lease import heartbeat_interval_s
from tests.extraction.harness import Harness, default_pipeline, make_harness

WORKER_ID = "worker-final"


class CrashOnSuccessPipeline:
    """Fails every placement that carries an extraction; unclassified placements work."""

    def __init__(self) -> None:
        self._inner = default_pipeline()

    def place_report(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult:
        if extraction_id is not None:
            raise RuntimeError("database went away")
        return self._inner.place_report(session, report_id, extraction_id)


def _run_one_job(
    session_factory: sessionmaker[Session], harness: Harness, payload: dict[str, str], key: str
) -> QueueJob:
    queue_settings = Settings(_env_file=None, queue_max_attempts=1)
    queue = PostgresQueue(session_factory, queue_settings)
    with session_factory() as session:
        queue.enqueue(session, EXTRACT_REPORT_TOPIC, payload, key)
        session.commit()
    [job] = queue.claim(EXTRACT_REPORT_TOPIC, WORKER_ID, 1)
    ExtractReportHandler(
        harness.manager,
        queue,
        worker_id=WORKER_ID,
        heartbeat_interval_s=heartbeat_interval_s(queue_settings.queue_lease_s),
    ).handle(job)
    with session_factory() as session:
        row = session.get(QueueJob, job.id)
        assert row is not None
        session.expunge(row)
        return row


def _assert_one_unclassified_incident(
    session_factory: sessionmaker[Session], report_id: uuid.UUID
) -> None:
    with session_factory() as session:
        [link] = session.scalars(
            select(IncidentReport).where(IncidentReport.deleted_at.is_(None))
        ).all()
        [incident] = session.scalars(select(Incident)).all()
    assert link.report_id == report_id
    assert link.incident_id == incident.id
    assert incident.damage_type is None
    assert incident.priority is None


def test_crash_on_the_last_attempt_places_the_report_unclassified(
    session_factory: sessionmaker[Session],
) -> None:
    harness = make_harness(session_factory, pipeline=CrashOnSuccessPipeline())
    report_id = harness.add_report()

    job = _run_one_job(session_factory, harness, {"report_id": str(report_id)}, str(report_id))

    assert job.status == JobStatus.FAILED
    assert job.last_error is not None
    assert job.last_error.startswith("RuntimeError: ")
    _assert_one_unclassified_incident(session_factory, report_id)


def test_invalid_payload_on_the_last_attempt_places_a_readable_report(
    session_factory: sessionmaker[Session],
) -> None:
    harness = make_harness(session_factory)
    report_id = harness.add_report()
    payload = {"report_id": str(report_id), "extra": "not allowed"}

    job = _run_one_job(session_factory, harness, payload, str(report_id))

    assert job.status == JobStatus.FAILED
    assert job.last_error is not None
    assert job.last_error.startswith("INVALID_PAYLOAD: ")
    _assert_one_unclassified_incident(session_factory, report_id)
