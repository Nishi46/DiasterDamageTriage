"""Edge case 1: workers claiming at the same moment never share a job."""

import threading
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import JobStatus
from app.models.queue_jobs import QueueJob
from app.queue.postgres import PostgresQueue

TOPIC = "extract_report"
JOB_COUNT = 50
WORKER_COUNT = 4
CLAIM_BATCH = 3


def _seed(session_factory: sessionmaker[Session], settings: Settings) -> set[uuid.UUID]:
    with session_factory() as session:
        seeder = PostgresQueue(session_factory, settings)
        ids = {seeder.enqueue(session, TOPIC, {"n": n}, f"job-{n}") for n in range(JOB_COUNT)}
        session.commit()
    return ids


def _claim_concurrently(
    session_factory: sessionmaker[Session], settings: Settings
) -> list[list[uuid.UUID]]:
    start = threading.Barrier(WORKER_COUNT)

    def work(worker_index: int) -> list[uuid.UUID]:
        # Each worker has its own queue; every claim opens its own session from the factory.
        queue = PostgresQueue(session_factory, settings)
        worker_id = f"worker-{worker_index}"
        claimed: list[uuid.UUID] = []
        start.wait()
        while jobs := queue.claim(TOPIC, worker_id, limit=CLAIM_BATCH):
            assert all(job.locked_by == worker_id for job in jobs)
            claimed.extend(job.id for job in jobs)
        return claimed

    with ThreadPoolExecutor(max_workers=WORKER_COUNT) as pool:
        return list(pool.map(work, range(WORKER_COUNT)))


def _assert_each_claimed_once(per_worker: list[list[uuid.UUID]], all_ids: set[uuid.UUID]) -> None:
    counts = Counter(job_id for claimed in per_worker for job_id in claimed)
    duplicates = [job_id for job_id, count in counts.items() if count > 1]
    assert duplicates == []
    assert set(counts) == all_ids
    assert sum(len(claimed) for claimed in per_worker) == JOB_COUNT
    # Otherwise one worker could have drained the queue alone and nothing was contended.
    assert sum(1 for claimed in per_worker if claimed) > 1


def _statuses_and_attempts(session_factory: sessionmaker[Session]) -> set[tuple[str, int]]:
    with session_factory() as session:
        rows = session.execute(select(QueueJob.status, QueueJob.attempts)).all()
    return {(row.status, row.attempts) for row in rows}


def test_every_job_is_claimed_exactly_once(session_factory: sessionmaker[Session]) -> None:
    settings = Settings(_env_file=None)
    all_ids = _seed(session_factory, settings)

    per_worker = _claim_concurrently(session_factory, settings)

    _assert_each_claimed_once(per_worker, all_ids)
    assert _statuses_and_attempts(session_factory) == {(JobStatus.PROCESSING, 1)}


def test_every_expired_lease_is_reclaimed_exactly_once(
    session_factory: sessionmaker[Session],
) -> None:
    settings = Settings(_env_file=None)
    all_ids = _seed(session_factory, settings)
    with session_factory() as session:
        session.execute(
            update(QueueJob).values(
                status=JobStatus.PROCESSING,
                attempts=1,
                locked_by="crashed-worker",
                locked_until=func.now() - timedelta(seconds=1),
            )
        )
        session.commit()

    per_worker = _claim_concurrently(session_factory, settings)

    _assert_each_claimed_once(per_worker, all_ids)
    assert _statuses_and_attempts(session_factory) == {(JobStatus.PROCESSING, 2)}
