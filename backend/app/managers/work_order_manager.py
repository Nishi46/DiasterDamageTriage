"""Work orders (Feature 8): draft, read, update, refresh, approve and reject.

Owns the transactions and commits, like `IntakeManager`, since it runs per request.

- **Refresh calls the model only for a stale draft** whose description isn't edited; a
  fresh draft keeps its stored description, so a stray refresh spends no quota.
- **No model call while holding a lock.** Draft and refresh read the incident's version,
  then its facts, with no lock; end that transaction; write the description outside any
  transaction (committing the call's budget row at once); then lock and write. The order
  stores the version its facts were read at, so a merge during the call makes the new
  draft stale at once, which is true and safe.
- **Locks (R1 step 2 only; never the type lock).** Approve and refresh lock the incident
  row, then the order row. Draft locks the incident only. Update and reject lock the order
  only. Nothing locks an order and then an incident, so no cycle is possible.
- **Work order events never bump `incidents.version`** and never recalculate or rescore.
"""

import uuid
from collections.abc import Callable, Mapping
from http import HTTPStatus
from typing import Any, Final, TypeVar

from sqlalchemy.orm import Session

from app.api.errors import VALIDATION_ERROR_CODE, ApiError, ErrorDetail
from app.config import Settings
from app.domain import error_codes
from app.domain.enums import Actor, EventKind, IncidentStatus, WorkOrderStatus
from app.domain.work_orders import (
    EDITABLE_FIELDS,
    DescriptionResult,
    DraftOutcome,
    IncidentNow,
    IncidentSnapshot,
    RefreshOutcome,
    StructuredFields,
    WorkOrderRecord,
    WorkOrderView,
)
from app.extraction.budget import RATE_WINDOW
from app.priority.facts import MemberFacts
from app.repositories.extraction_pause_repository import ExtractionPauseRepository
from app.repositories.gemini_usage_repository import GeminiUsageRepository
from app.repositories.incident_repository import IncidentRepository
from app.repositories.priority_repository import PriorityRepository
from app.repositories.work_order_repository import WorkOrderRepository
from app.work_orders.build import build_structured, combined_hazards, people_in_danger
from app.work_orders.description import DescriptionWriter, llm_allowed, work_order_guard
from app.work_orders.rules import WorkOrderRules
from app.work_orders.stale import refresh_changes, staleness

T = TypeVar("T")

LIST_FIELDS: Final = frozenset({"equipment", "safety_notes"})
DESCRIPTION: Final = "description"
STALE_REASON_FIELD: Final = "stale_reason"

INCIDENT_NOT_FOUND_MESSAGE: Final = "There's no incident with that ID."
INCIDENT_NOT_OPEN_MESSAGE: Final = (
    "This incident is no longer open, so it can't get a new or refreshed work order."
)
ALREADY_APPROVED_MESSAGE: Final = (
    "This incident already has an approved work order. Reopen or change the incident to "
    "draft another."
)
NOT_FOUND_MESSAGE: Final = "There's no work order with that ID."
NOT_DRAFT_MESSAGE: Final = "This work order was already decided, so it can't be changed."
VERSION_CONFLICT_MESSAGE: Final = (
    "Someone else changed this work order. Reload to see their changes."
)
STALE_MESSAGE: Final = (
    "The incident changed since this draft was written. Refresh the draft before approving."
)
UNKNOWN_CREW_MESSAGE: Final = "Choose a crew from the list."
DUPLICATE_ITEM_MESSAGE: Final = "Each item can appear only once."


def _conflict(code: str, message: str, details: list[ErrorDetail] | None = None) -> ApiError:
    return ApiError(code=code, message=message, status=HTTPStatus.CONFLICT, details=details or [])


def _incident_not_found() -> ApiError:
    return ApiError(
        code=error_codes.INCIDENT_NOT_FOUND,
        message=INCIDENT_NOT_FOUND_MESSAGE,
        status=HTTPStatus.NOT_FOUND,
    )


def _not_found() -> ApiError:
    return ApiError(
        code=error_codes.WORK_ORDER_NOT_FOUND,
        message=NOT_FOUND_MESSAGE,
        status=HTTPStatus.NOT_FOUND,
    )


def _incident_not_open() -> ApiError:
    return _conflict(error_codes.INCIDENT_NOT_OPEN, INCIDENT_NOT_OPEN_MESSAGE)


def _validation(field: str, message: str) -> ApiError:
    return ApiError(
        code=VALIDATION_ERROR_CODE,
        message=message,
        status=HTTPStatus.UNPROCESSABLE_ENTITY,
        details=[ErrorDetail(field=field, message=message)],
    )


def _check_editable(record: WorkOrderRecord, version: int) -> None:
    """Not a draft first, then the version, so a double click reads as already decided."""
    if record.status is not WorkOrderStatus.DRAFT:
        raise _conflict(error_codes.WORK_ORDER_NOT_DRAFT, NOT_DRAFT_MESSAGE)
    if record.version != version:
        raise _conflict(error_codes.VERSION_CONFLICT, VERSION_CONFLICT_MESSAGE)


def _comparable(name: str, value: Any) -> Any:
    return tuple(value) if name in LIST_FIELDS else value


class WorkOrderManager:
    def __init__(
        self,
        *,
        session: Session,
        rules: WorkOrderRules,
        writer: DescriptionWriter,
        settings: Settings,
    ) -> None:
        self._session = session
        self._rules = rules
        self._writer = writer
        self._settings = settings
        self._orders = WorkOrderRepository(session)
        self._incidents = IncidentRepository(session)

    # Reads

    def read(self, work_order_id: uuid.UUID) -> WorkOrderView:
        try:
            record = self._orders.by_id(work_order_id)
            if record is None:
                raise _not_found()
            return self._view(record)
        finally:
            self._session.rollback()

    # Draft (algorithm note 1)

    def draft(self, incident_id: uuid.UUID, *, actor_name: str) -> DraftOutcome:
        try:
            snapshot = self._orders.incident_snapshot(incident_id)
            if snapshot is None:
                raise _incident_not_found()
            if snapshot.status is not IncidentStatus.OPEN:
                raise _incident_not_open()
            existing = self._orders.active_draft_for(incident_id)
            if existing is not None:
                return DraftOutcome(view=self._view(existing), created=False)
            if self._orders.approved_at_version(incident_id, snapshot.version):
                raise _conflict(error_codes.WORK_ORDER_ALREADY_APPROVED, ALREADY_APPROVED_MESSAGE)
            fields = self._structured(snapshot)
            allowed = self._llm_allowed()
        finally:
            # No snapshot stays open while the model is called.
            self._session.rollback()

        description = self._describe(fields, incident_id, work_order_id=None, allowed=allowed)

        def write() -> DraftOutcome:
            locked = self._incidents.lock_incidents([incident_id])
            if not locked or locked[0].status is not IncidentStatus.OPEN:
                raise _incident_not_open()
            if self._orders.approved_at_version(incident_id, locked[0].version):
                raise _conflict(error_codes.WORK_ORDER_ALREADY_APPROVED, ALREADY_APPROVED_MESSAGE)
            new_id = self._orders.insert_draft(
                incident_id=incident_id,
                incident_version=snapshot.version,
                fields=fields,
                description=description,
            )
            if new_id is None:
                # A concurrent draft won (edge 8): return it.
                winner = self._orders.active_draft_for(incident_id)
                if winner is None:
                    raise LookupError(f"Draft for incident {incident_id} vanished")
                return DraftOutcome(view=self._view(winner), created=False)
            self._incidents.insert_event(
                incident_id,
                kind=EventKind.WORK_ORDER_DRAFTED,
                actor=Actor.DISPATCHER,
                evidence={
                    "work_order_id": str(new_id),
                    "actor_name": actor_name,
                    "description_source": description.source.value,
                },
            )
            record = self._orders.by_id(new_id)
            if record is None:
                raise LookupError(f"No work order {new_id}")
            return DraftOutcome(view=self._view(record), created=True)

        return self._in_transaction(write)

    # Update

    def update(
        self, work_order_id: uuid.UUID, *, version: int, edits: Mapping[str, Any]
    ) -> WorkOrderView:
        def run() -> WorkOrderView:
            record = self._orders.lock(work_order_id)
            if record is None:
                raise _not_found()
            _check_editable(record, version)
            self._validate_edits(edits)
            changed = [
                name
                for name in EDITABLE_FIELDS
                if name in edits
                and _comparable(name, edits[name]) != _comparable(name, getattr(record, name))
            ]
            if not changed:
                # A no-op save: no write, no version bump, so a resend can't cause a conflict.
                return self._view(record)
            edited = tuple(dict.fromkeys([*record.edited_fields, *changed]))
            values = {name: edits[name] for name in changed}
            return self._view(self._orders.apply_update(work_order_id, values, edited=edited))

        return self._in_transaction(run)

    def _validate_edits(self, edits: Mapping[str, Any]) -> None:
        unknown = sorted(set(edits) - set(EDITABLE_FIELDS))
        if unknown:
            raise _validation(unknown[0], f"{unknown[0]} can't be edited.")
        crew = edits.get("crew_type")
        if crew is not None and not self._rules.has_crew(crew):
            raise _validation("crew_type", UNKNOWN_CREW_MESSAGE)
        for name in sorted(LIST_FIELDS):
            items = edits.get(name)
            if items is not None and len(set(items)) != len(items):
                raise _validation(name, DUPLICATE_ITEM_MESSAGE)

    # Refresh (algorithm note 2)

    def refresh(self, work_order_id: uuid.UUID, *, version: int) -> RefreshOutcome:
        try:
            record = self._orders.by_id(work_order_id)
            if record is None:
                raise _not_found()
            _check_editable(record, version)
            snapshot = self._orders.incident_snapshot(record.incident_id)
            if snapshot is None or snapshot.status is not IncidentStatus.OPEN:
                raise _incident_not_open()
            fields = self._structured(snapshot)
            # An edited description is the dispatcher's; a fresh draft's is already current,
            # so neither spends a model call.
            keep_description = (
                DESCRIPTION in record.edited_fields or not staleness(record, snapshot).is_stale
            )
            allowed = not keep_description and self._llm_allowed()
        finally:
            self._session.rollback()

        description = (
            None
            if keep_description
            else self._describe(
                fields, record.incident_id, work_order_id=record.id, allowed=allowed
            )
        )

        def write() -> RefreshOutcome:
            locked = self._incidents.lock_incidents([record.incident_id])
            current = self._orders.lock(work_order_id)
            if current is None:
                raise _not_found()
            _check_editable(current, version)
            if not locked or locked[0].status is not IncidentStatus.OPEN:
                raise _incident_not_open()
            changes = refresh_changes(
                current, fields, description=None if description is None else description.text
            )
            refreshed = self._orders.apply_refresh(
                work_order_id,
                fields=fields,
                description=description,
                incident_version=snapshot.version,
                skip=current.edited_fields,
            )
            return RefreshOutcome(view=self._view(refreshed), changes=changes)

        return self._in_transaction(write)

    # Decisions

    def approve(self, work_order_id: uuid.UUID, *, version: int, actor_name: str) -> WorkOrderView:
        def run() -> WorkOrderView:
            peeked = self._orders.by_id(work_order_id)
            if peeked is None:
                raise _not_found()
            self._incidents.lock_incidents([peeked.incident_id])
            record = self._orders.lock(work_order_id)
            if record is None:
                raise _not_found()
            _check_editable(record, version)
            stale = staleness(record, self._orders.incident_snapshot(record.incident_id))
            if stale.reason is not None:
                raise _conflict(
                    error_codes.WORK_ORDER_STALE,
                    STALE_MESSAGE,
                    [ErrorDetail(field=STALE_REASON_FIELD, message=stale.reason.value)],
                )
            approved = self._orders.decide(
                work_order_id, status=WorkOrderStatus.APPROVED, actor=actor_name, reason=None
            )
            self._incidents.insert_event(
                record.incident_id,
                kind=EventKind.WORK_ORDER_APPROVED,
                actor=Actor.DISPATCHER,
                evidence={
                    "work_order_id": str(work_order_id),
                    "actor_name": actor_name,
                    "incident_version": record.incident_version,
                },
            )
            return self._view(approved)

        return self._in_transaction(run)

    def reject(
        self, work_order_id: uuid.UUID, *, version: int, reason: str, actor_name: str
    ) -> WorkOrderView:
        """A stale draft can be rejected; the incident isn't locked."""

        def run() -> WorkOrderView:
            record = self._orders.lock(work_order_id)
            if record is None:
                raise _not_found()
            _check_editable(record, version)
            rejected = self._orders.decide(
                work_order_id, status=WorkOrderStatus.REJECTED, actor=actor_name, reason=reason
            )
            self._incidents.insert_event(
                record.incident_id,
                kind=EventKind.WORK_ORDER_REJECTED,
                actor=Actor.DISPATCHER,
                evidence={
                    "work_order_id": str(work_order_id),
                    "actor_name": actor_name,
                    "reason": reason,
                },
            )
            return self._view(rejected)

        return self._in_transaction(run)

    # Helpers

    def _members(self, incident_id: uuid.UUID) -> list[MemberFacts]:
        return PriorityRepository(self._session).member_facts([incident_id])[incident_id]

    def _structured(self, snapshot: IncidentSnapshot) -> StructuredFields:
        return build_structured(
            snapshot,
            self._members(snapshot.id),
            self._rules,
            self._settings.extraction_min_confidence,
        )

    def _view(self, record: WorkOrderRecord) -> WorkOrderView:
        snapshot = self._orders.incident_snapshot(record.incident_id)
        incident: IncidentNow | None = None
        if snapshot is not None:
            members = self._members(snapshot.id)
            min_confidence = self._settings.extraction_min_confidence
            incident = IncidentNow(
                snapshot=snapshot,
                hazards=combined_hazards(members, min_confidence),
                people_in_danger=people_in_danger(members, min_confidence),
            )
        return WorkOrderView(
            record=record,
            staleness=staleness(record, snapshot),
            incident=incident,
            crew_options=self._rules.crew_options(),
        )

    def _llm_allowed(self) -> bool:
        settings = self._settings
        if not (settings.work_order_use_llm and self._writer.has_model):
            return False  # skips the two reads
        return llm_allowed(
            use_llm=settings.work_order_use_llm,
            has_model=self._writer.has_model,
            pause=ExtractionPauseRepository(self._session).current(),
            usage=GeminiUsageRepository(self._session).usage(RATE_WINDOW),
            guard=work_order_guard(
                daily_budget=settings.gemini_daily_request_budget,
                reserve=settings.work_order_llm_reserve,
                rpm=settings.gemini_rpm,
            ),
        )

    def _describe(
        self,
        fields: StructuredFields,
        incident_id: uuid.UUID,
        *,
        work_order_id: uuid.UUID | None,
        allowed: bool,
    ) -> DescriptionResult:
        """Outside any transaction. A model call is committed to the budget at once, so a
        later 409 can't roll it off."""
        description = self._writer.write(fields, incident_id=incident_id, allowed=allowed)
        call = description.call
        if call is not None:
            self._in_transaction(
                lambda: self._orders.record_llm_call(
                    incident_id=incident_id, work_order_id=work_order_id, call=call
                )
            )
        return description

    def _in_transaction(self, run: Callable[[], T]) -> T:
        try:
            result = run()
        except BaseException:
            self._session.rollback()
            raise
        self._session.commit()
        return result
