"""The merge engine (Feature 5): places reports in incidents, and splits and undoes merges.

Every method runs in the caller's transaction and never commits. Each one that changes
membership follows contracts R1: the damage-type advisory lock, then the incident rows
`FOR UPDATE` in ascending ID order, then `expected_version`, then the writes and a version
bump. Then it recalculates the cached fields and calls priority once with every incident
whose membership changed. The decision itself is the pure `app.merge.decide`.
"""

import uuid
from collections.abc import Callable, Sequence
from http import HTTPStatus
from typing import Any

from sqlalchemy.orm import Session

from app.api.errors import ApiError, ErrorDetail
from app.config import Settings
from app.domain import error_codes
from app.domain.enums import Actor, EventKind, IncidentStatus
from app.domain.merge import (
    CreateReason,
    Decision,
    FailedCheck,
    MergeThresholds,
    PlacementInput,
    RankedCandidate,
    RejectedMember,
    SplitResult,
    StoredEvent,
    UndoResult,
)
from app.domain.placement import PlacementResult, is_low_confidence
from app.managers.placement_protocols import PriorityManager
from app.merge.decide import decide, first_failed_check
from app.repositories.incident_repository import IncidentRepository, LockedIncident
from app.repositories.merge_repository import MergeRepository


def _ids(values: Sequence[uuid.UUID]) -> list[str]:
    return [str(v) for v in values]


class SpatialMergeManager:
    def __init__(
        self,
        settings: Settings,
        priority: PriorityManager,
        *,
        reads: Callable[[Session], MergeRepository] = MergeRepository,
        writes: Callable[[Session], IncidentRepository] = IncidentRepository,
    ) -> None:
        self.thresholds = MergeThresholds.from_settings(settings)
        self._priority = priority
        self._reads = reads
        self._writes = writes

    # place

    def place(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult:
        writes = self._writes(session)
        existing = writes.active_incident_for_report(report_id)
        if existing is not None:
            return PlacementResult(
                incident_id=existing, event_kind=EventKind.CREATE, already_placed=True
            )
        reads = self._reads(session)
        report = reads.placement_input(report_id, extraction_id)
        if report is None:
            raise LookupError(f"No report {report_id}")

        reason = self._standalone_reason(report)
        if reason is not None:
            # These never merge, so they take no lock.
            evidence: dict[str, Any] = {}
            if reason is CreateReason.LOW_CONFIDENCE:
                evidence["confidence"] = report.confidence
            return self._create(session, report, reason, None, evidence)

        writes.lock_type(report.damage_type)
        decision = self._decide(session, report)
        if decision.winner is None or decision.survivor_id is None:
            return self._create(
                session, report, CreateReason.NO_CANDIDATE, decision.nearest_rejected, {}
            )
        return self._join(session, report, decision, decision.winner, decision.survivor_id)

    def _standalone_reason(self, report: PlacementInput) -> CreateReason | None:
        if report.extraction_id is None:
            return CreateReason.UNCLASSIFIED
        if report.confidence is None or is_low_confidence(
            report.confidence, self.thresholds.min_confidence
        ):
            return CreateReason.LOW_CONFIDENCE
        if not report.has_embedding:
            return CreateReason.NO_EMBEDDING
        if report.location is None:
            return CreateReason.NO_LOCATION
        return None

    def _decide(self, session: Session, report: PlacementInput) -> Decision:
        reads, writes = self._reads(session), self._writes(session)
        matches = reads.nearby_members(report, self.thresholds)
        blocked = reads.incidents_blocked_with(report.report_id, {m.incident_id for m in matches})
        passing = {
            m.incident_id
            for m in matches
            if first_failed_check(m, self.thresholds) is None and m.incident_id not in blocked
        }
        # A dispatcher may have closed a candidate since the search; closing takes only the
        # row lock, so re-check under it and drop any that aren't open any more.
        still_open = {
            row.id
            for row in writes.lock_incidents(passing)
            if row.status is IncidentStatus.OPEN and row.damage_type == report.damage_type
        }
        matches = [m for m in matches if m.incident_id not in passing - still_open]
        pairs = (
            reads.blocked_incident_pairs(still_open)
            if self.thresholds.allow_incident_merge
            else set()
        )
        decision = decide(
            matches, reads.candidate_incidents(still_open), blocked, pairs, self.thresholds
        )
        if decision.winner is None and not matches:
            nearest = reads.nearest_member(report)
            if nearest is not None:
                failed = first_failed_check(nearest, self.thresholds) or FailedCheck.DISTANCE
                decision = Decision(
                    winner=None,
                    survivor_id=None,
                    absorbed_ids=(),
                    runner_up=None,
                    candidate_count=0,
                    nearest_rejected=RejectedMember(nearest, failed),
                )
        return decision

    def _create(
        self,
        session: Session,
        report: PlacementInput,
        reason: CreateReason,
        nearest: RejectedMember | None,
        extra: dict[str, Any],
    ) -> PlacementResult:
        writes = self._writes(session)
        incident_id = writes.insert_empty_incident()
        event_id = writes.insert_event(
            incident_id,
            kind=EventKind.CREATE,
            actor=Actor.SYSTEM,
            evidence={
                "report_id": str(report.report_id),
                "reason": reason.value,
                **extra,
                "nearest_rejected": None if nearest is None else _rejected_evidence(nearest),
                "thresholds": self.thresholds.as_evidence(),
            },
        )
        writes.insert_links([report.report_id], incident_id, added_by_event_id=event_id)
        self._finish(session, [incident_id], bump=[])
        return PlacementResult(
            incident_id=incident_id, event_kind=EventKind.CREATE, already_placed=False
        )

    def _join(
        self,
        session: Session,
        report: PlacementInput,
        decision: Decision,
        winner: RankedCandidate,
        survivor_id: uuid.UUID,
    ) -> PlacementResult:
        writes = self._writes(session)
        match = winner.match
        runner_up = decision.runner_up
        join_id = writes.insert_event(
            survivor_id,
            kind=EventKind.MERGE,
            actor=Actor.SYSTEM,
            evidence={
                "report_ids": [str(report.report_id)],
                "report_id": str(report.report_id),
                "absorbed_incident_id": None,
                "matched_report_id": str(match.report_id),
                "distance_m": match.distance_m,
                "similarity": match.similarity,
                "time_gap_s": match.time_gap_s,
                "candidate_count": decision.candidate_count,
                "runner_up": None
                if runner_up is None
                else {
                    "incident_id": str(runner_up.incident_id),
                    "similarity": runner_up.match.similarity,
                    "distance_m": runner_up.match.distance_m,
                },
                "thresholds": self.thresholds.as_evidence(),
            },
        )
        writes.insert_links([report.report_id], survivor_id, added_by_event_id=join_id)
        for absorbed_id in decision.absorbed_ids:
            self._absorb(session, absorbed_id, survivor_id, report.report_id)
        changed = [survivor_id, *decision.absorbed_ids]
        self._finish(session, changed, bump=changed)
        return PlacementResult(
            incident_id=survivor_id, event_kind=EventKind.MERGE, already_placed=False
        )

    def _absorb(
        self,
        session: Session,
        absorbed_id: uuid.UUID,
        survivor_id: uuid.UUID,
        bridging_report_id: uuid.UUID,
    ) -> None:
        writes = self._writes(session)
        moving = writes.active_report_ids(absorbed_id)
        survivor_event, absorbed_event = uuid.uuid4(), uuid.uuid4()
        evidence = {
            "report_ids": _ids(moving),
            "moved_report_ids": _ids(moving),
            "bridging_report_id": str(bridging_report_id),
            "absorbed_incident_id": str(absorbed_id),
            "survivor_incident_id": str(survivor_id),
            "thresholds": self.thresholds.as_evidence(),
        }
        for incident_id, event_id, paired in (
            (survivor_id, survivor_event, absorbed_event),
            (absorbed_id, absorbed_event, survivor_event),
        ):
            writes.insert_event(
                incident_id,
                kind=EventKind.MERGE,
                actor=Actor.SYSTEM,
                evidence={**evidence, "paired_event_id": str(paired)},
                event_id=event_id,
            )
        moved = writes.soft_delete_links(absorbed_id, moving, removed_by_event_id=absorbed_event)
        writes.insert_links(moved, survivor_id, added_by_event_id=survivor_event)
        writes.set_merged(absorbed_id, survivor_id)

    # split and undo

    def split(
        self,
        session: Session,
        *,
        incident_id: uuid.UUID,
        report_ids: Sequence[uuid.UUID],
        actor: Actor,
        actor_name: str | None = None,
        expected_version: int | None = None,
    ) -> SplitResult:
        writes = self._writes(session)
        self._lock_source(session, incident_id, expected_version)
        active = writes.active_report_ids(incident_id)
        moving = list(dict.fromkeys(report_ids))
        missing = [r for r in moving if r not in active]
        if missing or not moving:
            raise _error(
                error_codes.REPORT_NOT_IN_INCIDENT,
                "Some of those reports aren't in this incident.",
                HTTPStatus.BAD_REQUEST,
            )
        remaining = [r for r in active if r not in moving]
        if not remaining:
            raise _error(
                error_codes.SPLIT_WOULD_EMPTY_INCIDENT,
                "At least one report has to stay in the incident.",
                HTTPStatus.BAD_REQUEST,
            )

        created_id = writes.insert_empty_incident()
        split_event, create_event = uuid.uuid4(), uuid.uuid4()
        moved = writes.soft_delete_links(incident_id, moving, removed_by_event_id=split_event)
        writes.insert_links(moved, created_id, added_by_event_id=create_event)
        blocks = writes.insert_blocks([(m, r) for m in moved for r in remaining], split_event)
        writes.insert_event(
            incident_id,
            kind=EventKind.SPLIT,
            actor=actor,
            evidence={
                "report_ids": _ids(moved),
                "new_incident_id": str(created_id),
                "blocks_written": blocks,
                "actor_name": actor_name,
                "thresholds": self.thresholds.as_evidence(),
            },
            event_id=split_event,
        )
        writes.insert_event(
            created_id,
            kind=EventKind.CREATE,
            actor=actor,
            evidence={
                "reason": CreateReason.SPLIT.value,
                "report_ids": _ids(moved),
                "source_incident_id": str(incident_id),
                "actor_name": actor_name,
                "thresholds": self.thresholds.as_evidence(),
            },
            event_id=create_event,
        )
        self._finish(session, [incident_id, created_id], bump=[incident_id])
        return SplitResult(
            source_incident_id=incident_id,
            created_incident_id=created_id,
            merge_blocks_created=blocks,
        )

    def undo(
        self,
        session: Session,
        *,
        incident_id: uuid.UUID,
        event_id: uuid.UUID,
        actor: Actor,
        actor_name: str | None = None,
        expected_version: int | None = None,
    ) -> UndoResult:
        writes, reads = self._writes(session), self._reads(session)
        if writes.peek(incident_id) is None:
            raise _not_found()
        event = reads.merge_event(event_id)
        if event is None:
            raise _error(
                error_codes.EVENT_NOT_FOUND, "There's no event with that ID.", HTTPStatus.NOT_FOUND
            )
        absorbed_id = _undoable(event, incident_id)
        locked = self._lock_source(
            session,
            incident_id,
            expected_version,
            also_lock=() if absorbed_id is None else [absorbed_id],
        )
        if absorbed_id is not None:
            _check_still_absorbed(locked.get(absorbed_id), absorbed_id, incident_id)
        if reads.is_undone(event_id):
            raise _error(
                error_codes.ALREADY_UNDONE, "That merge was already undone.", HTTPStatus.CONFLICT
            )
        brought_in = event.evidence.get("report_ids", [])
        moving = writes.links_added_by(event_id, incident_id)
        skipped = [uuid.UUID(r) for r in brought_in if uuid.UUID(r) not in moving]
        if not moving:
            raise _error(
                error_codes.NOTHING_TO_UNDO,
                "None of the reports that merge brought in are still in this incident.",
                HTTPStatus.CONFLICT,
            )
        remaining = [r for r in writes.active_report_ids(incident_id) if r not in moving]
        if not remaining:
            raise _error(
                error_codes.SPLIT_WOULD_EMPTY_INCIDENT,
                "Undoing that merge would leave this incident with no reports.",
                HTTPStatus.BAD_REQUEST,
            )

        source_undo, target_event = uuid.uuid4(), uuid.uuid4()
        if absorbed_id is None:
            target_id = writes.insert_empty_incident()
        else:
            target_id = absorbed_id
            writes.reopen(absorbed_id)
        moved = writes.soft_delete_links(incident_id, moving, removed_by_event_id=source_undo)
        writes.insert_links(moved, target_id, added_by_event_id=target_event)
        blocks = writes.insert_blocks([(m, r) for m in moved for r in remaining], source_undo)
        evidence = {
            "report_ids_moved": _ids(moved),
            "report_ids_skipped": _ids(skipped),
            "target_incident_id": str(target_id),
            "restored": absorbed_id is not None,
            "blocks_written": blocks,
            "actor_name": actor_name,
            "thresholds": self.thresholds.as_evidence(),
        }
        writes.insert_event(
            incident_id,
            kind=EventKind.UNDO,
            actor=actor,
            evidence=evidence,
            reverses_event_id=event_id,
            event_id=source_undo,
        )
        if absorbed_id is None:
            writes.insert_event(
                target_id,
                kind=EventKind.CREATE,
                actor=actor,
                evidence={
                    "reason": CreateReason.UNDO.value,
                    "report_ids": _ids(moved),
                    "source_incident_id": str(incident_id),
                    "actor_name": actor_name,
                    "thresholds": self.thresholds.as_evidence(),
                },
                event_id=target_event,
            )
        else:
            # The restored side reverses its own half, so neither half shows as undoable.
            writes.insert_event(
                target_id,
                kind=EventKind.UNDO,
                actor=actor,
                evidence=evidence,
                reverses_event_id=uuid.UUID(event.evidence["paired_event_id"]),
                event_id=target_event,
            )
        bump = [incident_id] if absorbed_id is None else [incident_id, absorbed_id]
        self._finish(session, [incident_id, target_id], bump=bump)
        return UndoResult(
            source_incident_id=incident_id,
            target_incident_id=target_id,
            restored=absorbed_id is not None,
            report_ids_moved=tuple(moved),
            report_ids_skipped=tuple(skipped),
            merge_blocks_created=blocks,
        )

    # shared

    def _lock_source(
        self,
        session: Session,
        incident_id: uuid.UUID,
        expected_version: int | None,
        *,
        also_lock: Sequence[uuid.UUID] = (),
    ) -> dict[uuid.UUID, LockedIncident]:
        """R1 for split and undo: the type lock for the incident's type, then every row
        `FOR UPDATE` in ID order, then status and `expected_version` on the source."""
        writes = self._writes(session)
        seen = writes.peek(incident_id)
        if seen is None:
            raise _not_found()
        writes.lock_type(seen.damage_type)
        rows = {row.id: row for row in writes.lock_incidents([incident_id, *also_lock])}
        row = rows.get(incident_id)
        if row is None:
            raise _not_found()
        if row.damage_type != seen.damage_type:
            # Advisory locks can't be swapped mid-transaction, and taking a second type lock
            # out of order could deadlock: the caller reloads and tries again.
            raise _error(
                error_codes.VERSION_CONFLICT,
                "This incident changed while you were working on it. Reload it and try again.",
                HTTPStatus.CONFLICT,
                details=[ErrorDetail(field="damage_type", message="the incident's type changed")],
            )
        if row.status is IncidentStatus.CLOSED:
            raise _error(
                error_codes.INCIDENT_CLOSED, "This incident is closed.", HTTPStatus.CONFLICT
            )
        if row.status is not IncidentStatus.OPEN:
            raise _error(
                error_codes.INCIDENT_NOT_OPEN,
                "This incident was merged into another one.",
                HTTPStatus.CONFLICT,
            )
        if expected_version is not None and expected_version != row.version:
            raise _error(
                error_codes.VERSION_CONFLICT,
                "This incident changed while you were working on it. Reload it and try again.",
                HTTPStatus.CONFLICT,
                details=[
                    ErrorDetail(field="expected_version", message=f"current is {row.version}")
                ],
            )
        return rows

    def _finish(
        self, session: Session, changed: Sequence[uuid.UUID], *, bump: Sequence[uuid.UUID]
    ) -> None:
        """Version bump for existing incidents, cached fields, then priority once."""
        writes = self._writes(session)
        writes.bump_versions(bump)
        writes.recalculate_cached(
            changed,
            min_radius_m=self.thresholds.min_radius_m,
            min_confidence=self.thresholds.min_confidence,
        )
        self._priority.recalculate(session, list(changed))


def _rejected_evidence(rejected: RejectedMember) -> dict[str, Any]:
    match = rejected.match
    return {
        "incident_id": str(match.incident_id),
        "failed_check": rejected.failed_check.value,
        "distance_m": match.distance_m,
        "similarity": match.similarity,
        "time_gap_s": match.time_gap_s,
    }


def _error(
    code: str, message: str, status: HTTPStatus, *, details: Sequence[ErrorDetail] = ()
) -> ApiError:
    return ApiError(code=code, message=message, status=status, details=details)


def _not_found() -> ApiError:
    return _error(
        error_codes.INCIDENT_NOT_FOUND, "There's no incident with that ID.", HTTPStatus.NOT_FOUND
    )


def _check_still_absorbed(
    absorbed: LockedIncident | None, absorbed_id: uuid.UUID, survivor_id: uuid.UUID
) -> None:
    """Reopening is only safe while the absorbed incident is still merged into this one."""
    if (
        absorbed is not None
        and absorbed.status is IncidentStatus.MERGED
        and absorbed.merged_into_id == survivor_id
    ):
        return
    raise _error(
        error_codes.VERSION_CONFLICT,
        "The incident that merge absorbed has changed since. Reload it and try again.",
        HTTPStatus.CONFLICT,
        details=[
            ErrorDetail(
                field="absorbed_incident_id",
                message=f"{absorbed_id} is no longer merged into this incident",
            )
        ],
    )


def _undoable(event: StoredEvent, incident_id: uuid.UUID) -> uuid.UUID | None:
    """Raises unless the event is a merge on this incident's survivor side. Returns the
    absorbed incident for an absorption, None for a report that joined."""
    absorbed = event.evidence.get("absorbed_incident_id")
    if (
        event.kind is not EventKind.MERGE
        or event.incident_id != incident_id
        or (absorbed is not None and str(event.incident_id) == absorbed)
    ):
        raise _error(
            error_codes.EVENT_NOT_UNDOABLE,
            "Only a merge on this incident can be undone.",
            HTTPStatus.BAD_REQUEST,
        )
    return None if absorbed is None else uuid.UUID(absorbed)
