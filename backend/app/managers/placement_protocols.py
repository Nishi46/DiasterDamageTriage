"""The placement interfaces the worker depends on (Feature 3 spec, "Hand-off").

The worker calls `IncidentPipeline.place_report` inside the transaction that saves the
extraction. Features 5 and 6 replace the placeholder `MergeManager` and `PriorityManager`
in `app/worker/wiring.py`; the worker itself doesn't change.
"""

import uuid
from collections.abc import Sequence
from typing import Protocol

from sqlalchemy.orm import Session

from app.domain.enums import Actor
from app.domain.merge import SplitResult, UndoResult
from app.domain.placement import PlacementResult


class IncidentPipeline(Protocol):
    def place_report(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult:
        """Place the report in an incident. `extraction_id=None` places it unclassified
        after its final failed attempt. Runs in the caller's transaction; never commits."""
        ...


class MergeManager(Protocol):
    """All three run in the caller's transaction and never commit. `split` and `undo`
    raise `ApiError` with the codes in `app/domain/error_codes.py` (Feature 7 maps them)."""

    def place(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult: ...

    def split(
        self,
        session: Session,
        *,
        incident_id: uuid.UUID,
        report_ids: Sequence[uuid.UUID],
        actor: Actor,
        actor_name: str | None = None,
        expected_version: int | None = None,
    ) -> SplitResult: ...

    def undo(
        self,
        session: Session,
        *,
        incident_id: uuid.UUID,
        event_id: uuid.UUID,
        actor: Actor,
        actor_name: str | None = None,
        expected_version: int | None = None,
    ) -> UndoResult: ...


class PriorityManager(Protocol):
    def recalculate(self, session: Session, incident_ids: Sequence[uuid.UUID]) -> None: ...
