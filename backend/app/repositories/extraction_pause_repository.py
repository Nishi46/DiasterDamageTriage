"""The extraction pause, kept in `system_flags` so the API process can read what the worker set.

A pause always carries `resumes_at`, and `current()` compares it with the database's now(),
so a worker that dies while paused never leaves the pause stuck.
"""

from datetime import UTC, datetime
from typing import Final

from sqlalchemy import DateTime, Text, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.domain.enums import ExtractionPauseReason
from app.domain.extraction_pause import NOT_PAUSED, ExtractionPause
from app.models._columns import EMPTY_OBJECT
from app.models.system_flags import SystemFlag

EXTRACTION_PAUSE_KEY: Final = "extraction_pause"


class ExtractionPauseRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def current(self) -> ExtractionPause:
        resumes_at = func.cast(SystemFlag.value["resumes_at"].astext, DateTime(timezone=True))
        row = self._session.execute(
            select(
                func.cast(SystemFlag.value["reason"].astext, Text).label("reason"),
                resumes_at.label("resumes_at"),
            ).where(SystemFlag.key == EXTRACTION_PAUSE_KEY, resumes_at > func.now())
        ).one_or_none()
        if row is None or row.reason is None:
            return NOT_PAUSED
        return ExtractionPause(
            paused=True,
            reason=ExtractionPauseReason(row.reason),
            resumes_at=row.resumes_at.astimezone(UTC),
        )

    def set_paused(self, reason: ExtractionPauseReason, resumes_at: datetime) -> None:
        """Upsert the pause in the caller's transaction."""
        value = {"reason": reason.value, "resumes_at": resumes_at.astimezone(UTC).isoformat()}
        self._session.execute(
            insert(SystemFlag)
            .values(key=EXTRACTION_PAUSE_KEY, value=value)
            .on_conflict_do_update(index_elements=[SystemFlag.key], set_={"value": value})
        )

    def clear(self) -> None:
        """Ends the pause in the caller's transaction. Writes nothing when there is none."""
        self._session.execute(
            update(SystemFlag)
            .where(SystemFlag.key == EXTRACTION_PAUSE_KEY, SystemFlag.value != EMPTY_OBJECT)
            .values(value=EMPTY_OBJECT)
            .execution_options(synchronize_session=False)
        )
