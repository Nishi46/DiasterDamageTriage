"""The dispatcher's incident actions (Feature 7): split, undo, close and reopen.

The only Feature 7 code that commits. Split and undo delegate to the merge manager, which
takes the R1 locks and checks `expected_version`. Close and reopen don't change membership,
so they take only R1 step 2 (the row lock), then check the version before the status, so a
stale page always gets `VERSION_CONFLICT`. Any `ApiError` rolls the whole action back.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from http import HTTPStatus
from typing import TypeVar

from sqlalchemy.orm import Session

from app.api.errors import ApiError, ErrorDetail
from app.domain import error_codes
from app.domain.enums import Actor, ClosedReason, EventKind, IncidentStatus
from app.domain.incident_detail import IncidentSummary
from app.managers.placement_protocols import MergeManager, PriorityManager
from app.repositories.incident_repository import IncidentRepository

T = TypeVar("T")

# The merge manager's wording, so every stale page reads the same.
VERSION_CONFLICT_MESSAGE = (
    "This incident changed while you were working on it. Reload it and try again."
)


@dataclass(frozen=True, slots=True)
class SplitOutcome:
    source: IncidentSummary
    created: IncidentSummary
    merge_blocks_created: int


@dataclass(frozen=True, slots=True)
class UndoOutcome:
    source: IncidentSummary
    target: IncidentSummary
    restored: bool
    report_ids_moved: tuple[uuid.UUID, ...]
    report_ids_skipped: tuple[uuid.UUID, ...]
    merge_blocks_created: int


@dataclass(frozen=True, slots=True)
class StatusOutcome:
    id: uuid.UUID
    status: IncidentStatus
    closed_reason: ClosedReason | None
    version: int


class IncidentActionManager:
    def __init__(
        self,
        *,
        session: Session,
        merge: MergeManager,
        priority: PriorityManager,
        writes: Callable[[Session], IncidentRepository] = IncidentRepository,
    ) -> None:
        self._session = session
        self._merge = merge
        self._priority = priority
        self._writes = writes

    def split(
        self,
        *,
        incident_id: uuid.UUID,
        report_ids: Sequence[uuid.UUID],
        expected_version: int,
        actor_name: str,
    ) -> SplitOutcome:
        def run() -> SplitOutcome:
            result = self._merge.split(
                self._session,
                incident_id=incident_id,
                report_ids=report_ids,
                actor=Actor.DISPATCHER,
                actor_name=actor_name,
                expected_version=expected_version,
            )
            source, created = self._summaries(result.source_incident_id, result.created_incident_id)
            return SplitOutcome(
                source=source, created=created, merge_blocks_created=result.merge_blocks_created
            )

        return self._in_transaction(run)

    def undo(
        self,
        *,
        incident_id: uuid.UUID,
        event_id: uuid.UUID,
        expected_version: int,
        actor_name: str,
    ) -> UndoOutcome:
        def run() -> UndoOutcome:
            result = self._merge.undo(
                self._session,
                incident_id=incident_id,
                event_id=event_id,
                actor=Actor.DISPATCHER,
                actor_name=actor_name,
                expected_version=expected_version,
            )
            source, target = self._summaries(result.source_incident_id, result.target_incident_id)
            return UndoOutcome(
                source=source,
                target=target,
                restored=result.restored,
                report_ids_moved=result.report_ids_moved,
                report_ids_skipped=result.report_ids_skipped,
                merge_blocks_created=result.merge_blocks_created,
            )

        return self._in_transaction(run)

    def close(
        self,
        *,
        incident_id: uuid.UUID,
        expected_version: int,
        reason: ClosedReason,
        note: str | None,
        actor_name: str,
    ) -> StatusOutcome:
        return self._in_transaction(
            lambda: self._change_status(
                incident_id,
                expected_version,
                to=IncidentStatus.CLOSED,
                reason=reason,
                note=note,
                actor_name=actor_name,
            )
        )

    def reopen(
        self, *, incident_id: uuid.UUID, expected_version: int, actor_name: str
    ) -> StatusOutcome:
        return self._in_transaction(
            lambda: self._change_status(
                incident_id,
                expected_version,
                to=IncidentStatus.OPEN,
                reason=None,
                note=None,
                actor_name=actor_name,
            )
        )

    def _change_status(
        self,
        incident_id: uuid.UUID,
        expected_version: int,
        *,
        to: IncidentStatus,
        reason: ClosedReason | None,
        note: str | None,
        actor_name: str,
    ) -> StatusOutcome:
        writes = self._writes(self._session)
        # No R1 type advisory lock: that lock orders merges that change membership or type,
        # and close and reopen change neither. The row lock plus `expected_version` is enough.
        locked = writes.lock_incidents([incident_id])
        if not locked:
            raise ApiError(
                code=error_codes.INCIDENT_NOT_FOUND,
                message="There's no incident with that ID.",
                status=HTTPStatus.NOT_FOUND,
            )
        row = locked[0]
        if row.version != expected_version:
            raise ApiError(
                code=error_codes.VERSION_CONFLICT,
                message=VERSION_CONFLICT_MESSAGE,
                status=HTTPStatus.CONFLICT,
                details=[
                    ErrorDetail(field="expected_version", message=f"current is {row.version}")
                ],
            )
        allowed_from = IncidentStatus.OPEN if to is IncidentStatus.CLOSED else IncidentStatus.CLOSED
        if row.status is not allowed_from:
            raise ApiError(
                code=error_codes.INVALID_STATUS_TRANSITION,
                message=_transition_message(row.status, to),
                status=HTTPStatus.CONFLICT,
            )
        writes.set_status(incident_id, to, reason)
        writes.insert_event(
            incident_id,
            kind=EventKind.STATUS_CHANGE,
            actor=Actor.DISPATCHER,
            evidence={
                "from": row.status.value,
                "to": to.value,
                "reason": None if reason is None else reason.value,
                "note": note,
                "actor_name": actor_name,
            },
        )
        writes.bump_versions([incident_id])
        if to is IncidentStatus.OPEN:
            # The rules may have changed while it was closed; `rescore` skips closed ones.
            self._priority.recalculate(self._session, [incident_id])
        return StatusOutcome(
            id=incident_id, status=to, closed_reason=reason, version=row.version + 1
        )

    def _summaries(
        self, first: uuid.UUID, second: uuid.UUID
    ) -> tuple[IncidentSummary, IncidentSummary]:
        found = {s.id: s for s in self._writes(self._session).summaries([first, second])}
        return found[first], found[second]

    def _in_transaction(self, run: Callable[[], T]) -> T:
        try:
            outcome = run()
            self._session.commit()
        except BaseException:
            self._session.rollback()
            raise
        return outcome


def _transition_message(current: IncidentStatus, to: IncidentStatus) -> str:
    if current is IncidentStatus.MERGED:
        return "This incident was merged into another one."
    if to is IncidentStatus.CLOSED:
        return "This incident is already closed."
    return "This incident is already open."
