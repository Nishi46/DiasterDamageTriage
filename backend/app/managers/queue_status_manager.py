"""Combines the queue's job counts with the extraction pause the worker records.

The worker is another process, so the pause has to come from the database: Feature 3's
`ExtractionPauseRepository`, which stops reporting a pause once its `resumes_at` passes.
"""

from collections.abc import Callable, Mapping
from typing import Protocol

from sqlalchemy.orm import Session, sessionmaker

from app.domain.enums import JobStatus
from app.domain.extraction_pause import NOT_PAUSED, ExtractionPause
from app.domain.queue_status import QueueStatus
from app.repositories.extraction_pause_repository import ExtractionPauseRepository

QueueStats = Callable[[], Mapping[str, int]]


class ExtractionPauseReader(Protocol):
    def current(self) -> ExtractionPause: ...


class NeverPausedReader:
    def current(self) -> ExtractionPause:
        return NOT_PAUSED


class RepositoryPauseReader:
    """Reads the pause in its own short session, so the stream hub can call it from a thread."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def current(self) -> ExtractionPause:
        with self._session_factory() as session:
            return ExtractionPauseRepository(session).current()


class QueueStatusManager:
    def __init__(self, *, queue_stats: QueueStats, pause_reader: ExtractionPauseReader) -> None:
        self._queue_stats = queue_stats
        self._pause_reader = pause_reader

    def status(self) -> QueueStatus:
        counts = self._queue_stats()
        pause = self._pause_reader.current()
        return QueueStatus(
            pending=counts.get(JobStatus.PENDING.value, 0),
            processing=counts.get(JobStatus.PROCESSING.value, 0),
            done=counts.get(JobStatus.DONE.value, 0),
            failed=counts.get(JobStatus.FAILED.value, 0),
            extraction_paused=pause.paused,
            reason=pause.reason if pause.paused else None,
            resumes_at=pause.resumes_at if pause.paused else None,
        )
