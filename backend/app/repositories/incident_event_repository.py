"""The live stream's read of `incident_events` (Feature 4).

The poller reads a window that starts `lookback_s` before its cursor rather than strictly
after it: `created_at` is the writing transaction's *start* time, so a transaction that
commits late can land behind a cursor that has already moved on. The caller passes the
IDs it has already seen as `exclude`, which also keeps a window holding more than `limit`
events from returning the same rows every time.
"""

import uuid
from collections.abc import Collection
from datetime import datetime, timedelta

from sqlalchemy import Select, all_, bindparam, func, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Session, sessionmaker

from app.domain.stream import IncidentEventRef
from app.models.incidents import IncidentEvent


def after_statement(
    cursor: datetime, *, lookback_s: float, limit: int, exclude: Collection[uuid.UUID] = ()
) -> Select[uuid.UUID, datetime, uuid.UUID]:
    statement = select(IncidentEvent.incident_id, IncidentEvent.created_at, IncidentEvent.id).where(
        IncidentEvent.created_at > cursor - timedelta(seconds=lookback_s)
    )
    if exclude:
        # One array parameter rather than one bind per seen ID (up to a few thousand).
        seen = bindparam("exclude", value=list(exclude), type_=ARRAY(PG_UUID(as_uuid=True)))
        statement = statement.where(IncidentEvent.id != all_(seen))
    return statement.order_by(IncidentEvent.created_at, IncidentEvent.id).limit(limit)


class IncidentEventRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def after(
        self,
        cursor: datetime,
        *,
        lookback_s: float,
        limit: int,
        exclude: Collection[uuid.UUID] = (),
    ) -> list[IncidentEventRef]:
        rows = self._session.execute(
            after_statement(cursor, lookback_s=lookback_s, limit=limit, exclude=exclude)
        )
        return [
            IncidentEventRef(incident_id=row.incident_id, created_at=row.created_at, id=row.id)
            for row in rows
        ]

    def db_now(self) -> datetime:
        """The database's clock, which is what `created_at` is compared against."""
        return self._session.execute(select(func.now())).scalar_one()


class IncidentEventFeed:
    """The repository with a short-lived session per call, for the stream hub's thread reads."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def now(self) -> datetime:
        with self._session_factory() as session:
            return IncidentEventRepository(session).db_now()

    def after(
        self,
        cursor: datetime,
        *,
        lookback_s: float,
        limit: int,
        exclude: Collection[uuid.UUID],
    ) -> list[IncidentEventRef]:
        with self._session_factory() as session:
            return IncidentEventRepository(session).after(
                cursor, lookback_s=lookback_s, limit=limit, exclude=exclude
            )
