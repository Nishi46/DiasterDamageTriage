"""Queue on the `queue_jobs` table, using FOR UPDATE SKIP LOCKED.

Every time comparison and lease uses the database's now(), never the worker's
clock, so clock drift between processes can't let two workers hold one job.
"""

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Row, and_, case, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import JobStatus
from app.models.queue_jobs import QueueJob
from app.queue.backoff import backoff
from app.queue.base import Job

_JOB_COLUMNS = (
    QueueJob.id,
    QueueJob.topic,
    QueueJob.payload,
    QueueJob.dedupe_key,
    QueueJob.status,
    QueueJob.attempts,
    QueueJob.max_attempts,
    QueueJob.run_at,
    QueueJob.locked_until,
    QueueJob.locked_by,
)


class PostgresQueue:
    def __init__(self, session_factory: sessionmaker[Session], settings: Settings) -> None:
        self._session_factory = session_factory
        self._settings = settings

    def enqueue(
        self, session: Session, topic: str, payload: dict[str, Any], dedupe_key: str
    ) -> uuid.UUID:
        # Runs in the caller's transaction and never commits, so a report and its job land together.
        inserted: uuid.UUID | None = session.scalar(
            insert(QueueJob)
            .values(
                topic=topic,
                payload=payload,
                dedupe_key=dedupe_key,
                status=JobStatus.PENDING,
                max_attempts=self._settings.queue_max_attempts,
            )
            .on_conflict_do_nothing(index_elements=[QueueJob.topic, QueueJob.dedupe_key])
            .returning(QueueJob.id)
        )
        if inserted is not None:
            return inserted
        return session.scalars(
            select(QueueJob.id).where(QueueJob.topic == topic, QueueJob.dedupe_key == dedupe_key)
        ).one()

    def claim(self, topic: str, worker_id: str, limit: int) -> list[Job]:
        if limit < 1:
            raise ValueError(f"limit must be at least 1, got {limit}")
        now = func.now()
        lease = timedelta(seconds=self._settings.queue_lease_s)
        lease_expired = and_(QueueJob.status == JobStatus.PROCESSING, QueueJob.locked_until < now)
        # MATERIALIZED makes Postgres run the locking SELECT exactly once. As a plain
        # `id IN (subquery)` the planner may re-run it, locking more rows than LIMIT allows.
        picked = (
            select(QueueJob.id)
            .where(
                QueueJob.topic == topic,
                or_(
                    and_(QueueJob.status == JobStatus.PENDING, QueueJob.run_at <= now),
                    lease_expired,
                ),
            )
            .order_by(QueueJob.run_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .cte("picked")
            .prefix_with("MATERIALIZED")
        )
        # A lease that expired on the last attempt means the job keeps killing its worker
        # (edge case 2). It is failed here, in the same statement, instead of handed out again.
        # concat_ws skips a NULL last_error, so an earlier fail() message is kept, not replaced.
        exhausted = QueueJob.attempts >= QueueJob.max_attempts
        statement = (
            update(QueueJob)
            .where(QueueJob.id == picked.c.id)
            .values(
                status=case((exhausted, JobStatus.FAILED.value), else_=JobStatus.PROCESSING.value),
                attempts=case((exhausted, QueueJob.attempts), else_=QueueJob.attempts + 1),
                locked_until=case((exhausted, None), else_=now + lease),
                locked_by=case((exhausted, QueueJob.locked_by), else_=literal(worker_id)),
                last_error=case(
                    (
                        exhausted,
                        func.concat_ws(
                            " | ",
                            QueueJob.last_error,
                            func.concat("lease expired after ", QueueJob.attempts, " attempts"),
                        ),
                    ),
                    else_=QueueJob.last_error,
                ),
            )
            .returning(*_JOB_COLUMNS)
            .execution_options(synchronize_session=False)
        )
        with self._session_factory() as session:
            rows = session.execute(statement).all()
            session.commit()
        return [_to_job(row) for row in rows if row.status == JobStatus.PROCESSING]

    def complete(self, job_id: uuid.UUID, worker_id: str) -> None:
        # Keeps locked_by as a record of which worker finished the job.
        with self._session_factory() as session:
            session.execute(
                update(QueueJob)
                .where(_held_by(job_id, worker_id))
                .values(status=JobStatus.DONE, locked_until=None)
                .execution_options(synchronize_session=False)
            )
            session.commit()

    def fail(self, job_id: uuid.UUID, worker_id: str, error: str, *, final: bool = False) -> None:
        with self._session_factory() as session:
            held = session.execute(
                select(QueueJob.attempts, QueueJob.max_attempts)
                .where(_held_by(job_id, worker_id))
                .with_for_update()
            ).one_or_none()
            if held is None:
                session.rollback()
                return
            if not final and held.attempts < held.max_attempts:
                retry_in = timedelta(seconds=backoff(held.attempts, self._settings))
                values: dict[str, Any] = {
                    "status": JobStatus.PENDING,
                    "run_at": func.now() + retry_in,
                    "locked_by": None,
                }
            else:
                values = {"status": JobStatus.FAILED}
            session.execute(
                update(QueueJob)
                .where(QueueJob.id == job_id)
                .values(locked_until=None, last_error=error, **values)
                .execution_options(synchronize_session=False)
            )
            session.commit()

    def defer(self, job_id: uuid.UUID, worker_id: str, run_at: datetime, reason: str) -> None:
        # Refunds the attempt claim() counted: a deferral is a postponement, not a failure,
        # so a long pause can't use up a job's attempts.
        with self._session_factory() as session:
            session.execute(
                update(QueueJob)
                .where(_held_by(job_id, worker_id))
                .values(
                    status=JobStatus.PENDING,
                    run_at=run_at,
                    attempts=func.greatest(QueueJob.attempts - 1, 0),
                    locked_until=None,
                    locked_by=None,
                    last_error=reason,
                )
                .execution_options(synchronize_session=False)
            )
            session.commit()

    def heartbeat(self, job_id: uuid.UUID, worker_id: str) -> bool:
        lease = timedelta(seconds=self._settings.queue_lease_s)
        with self._session_factory() as session:
            extended = session.scalar(
                update(QueueJob)
                .where(_held_by(job_id, worker_id))
                .values(locked_until=func.now() + lease)
                .returning(QueueJob.id)
                .execution_options(synchronize_session=False)
            )
            session.commit()
        return extended is not None

    def stats(self) -> dict[str, int]:
        counts = {status.value: 0 for status in JobStatus}
        with self._session_factory() as session:
            rows = session.execute(
                select(QueueJob.status, func.count()).group_by(QueueJob.status)
            ).all()
        for status, count in rows:
            counts[status] = count
        return counts


def _held_by(job_id: uuid.UUID, worker_id: str) -> ColumnElement[bool]:
    """The job is still leased to this worker; a reclaim by another worker breaks the match."""
    return and_(
        QueueJob.id == job_id,
        QueueJob.status == JobStatus.PROCESSING,
        QueueJob.locked_by == worker_id,
    )


def _to_job(row: Row[Any]) -> Job:
    return Job(
        id=row.id,
        topic=row.topic,
        payload=row.payload,
        dedupe_key=row.dedupe_key,
        status=JobStatus(row.status),
        attempts=row.attempts,
        max_attempts=row.max_attempts,
        run_at=row.run_at,
        locked_until=row.locked_until,
        locked_by=row.locked_by,
    )
