"""The queue contract shared by the Postgres queue and, later, the Kafka adapter."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy.orm import Session

from app.domain.enums import JobStatus


@dataclass(frozen=True, slots=True)
class Job:
    id: uuid.UUID
    topic: str
    payload: dict[str, Any]
    dedupe_key: str
    status: JobStatus
    attempts: int
    max_attempts: int
    run_at: datetime
    locked_until: datetime | None
    locked_by: str | None


class Queue(Protocol):
    def enqueue(
        self, session: Session, topic: str, payload: dict[str, Any], dedupe_key: str
    ) -> uuid.UUID:
        """Add a job in the caller's transaction. A duplicate dedupe_key returns the existing ID."""
        ...

    def claim(self, topic: str, worker_id: str, limit: int) -> list[Job]:
        """Lease up to `limit` runnable jobs to `worker_id`."""
        ...

    def complete(self, job_id: uuid.UUID, worker_id: str) -> None:
        """Mark the job done. Ignored unless `worker_id` still holds the job."""
        ...

    def fail(self, job_id: uuid.UUID, worker_id: str, error: str) -> None:
        """Schedule a retry, or mark the job failed when attempts are used up."""
        ...

    def stats(self) -> dict[str, int]:
        """Job counts for every status, including zeros."""
        ...
