"""Rule-based ranking (Feature 6): the only code that joins the priority repository to the
pure scoring in `app/priority/`.

`recalculate` runs in the caller's transaction, takes no locks of its own (the caller holds
the R1 locks) and writes no event: the caller's create, merge, split or undo event already
reaches the map. It writes only when the priority or the reasons differ, so the
`updated_at` trigger doesn't fire for nothing.
"""

import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass

from sqlalchemy.orm import Session, sessionmaker

from app.domain.enums import Actor, EventKind
from app.priority.facts import build_facts
from app.priority.rules import PriorityRules
from app.priority.scoring import score
from app.repositories.incident_repository import IncidentRepository
from app.repositories.priority_repository import PriorityRepository


@dataclass(frozen=True, slots=True)
class PriorityChange:
    incident_id: uuid.UUID
    before: int | None
    after: int


@dataclass(frozen=True, slots=True)
class RecomputeResult:
    rules_version: str
    open_incidents: int
    changed: int
    complete: bool  # False when the chunk limit stopped the run early


RULES_RECOMPUTED = "rules_recomputed"


class DefaultPriorityManager:
    def __init__(self, rules: PriorityRules, min_confidence: float) -> None:
        self._rules = rules
        self._min_confidence = min_confidence

    @property
    def rules_version(self) -> str:
        return self._rules.version

    def recalculate(self, session: Session, incident_ids: Sequence[uuid.UUID]) -> None:
        self.rescore(session, incident_ids)

    def rescore(self, session: Session, incident_ids: Sequence[uuid.UUID]) -> list[PriorityChange]:
        """Score the open incidents among `incident_ids`; merged and closed ones keep their
        last values. Returns the incidents whose priority or reasons changed."""
        unique = sorted(set(incident_ids))
        priorities = PriorityRepository(session)
        stored = priorities.open_incidents(unique)
        if not stored:
            return []
        members = priorities.member_facts(list(stored))
        incidents = IncidentRepository(session)
        changes: list[PriorityChange] = []
        for incident_id, current in sorted(stored.items()):
            facts = build_facts(current.damage_type, members[incident_id], self._min_confidence)
            priority, reasons = score(facts, self._rules)
            reason_rows = [asdict(reason) for reason in reasons]
            if priority == current.priority and reason_rows == current.reasons:
                continue
            incidents.set_priority([incident_id], priority=priority, reasons=reason_rows)
            changes.append(
                PriorityChange(incident_id=incident_id, before=current.priority, after=priority)
            )
        return changes

    def recompute_all(
        self, session_factory: sessionmaker[Session], *, chunk_size: int, max_chunks: int
    ) -> RecomputeResult:
        """Rescore every open incident after a rules change, one transaction per chunk.

        Each chunk takes row locks in ascending ID order (contract R1, like close and
        reopen) and writes one `status_change` event per changed incident, so the map
        updates through the event stream. `incidents.version` isn't bumped: membership
        didn't change.
        """
        seen = changed = 0
        after: uuid.UUID | None = None
        for _ in range(max_chunks):
            with session_factory() as session, session.begin():
                priorities = PriorityRepository(session)
                page = priorities.open_incident_ids_after(after, chunk_size)
                if not page:
                    return RecomputeResult(self._rules.version, seen, changed, complete=True)
                locked = priorities.lock_open(page)
                changes = self.rescore(session, locked)
                self._record(IncidentRepository(session), changes)
            seen += len(locked)
            changed += len(changes)
            after = page[-1]
            if len(page) < chunk_size:
                return RecomputeResult(self._rules.version, seen, changed, complete=True)
        with session_factory() as session:
            more = PriorityRepository(session).open_incident_ids_after(after, 1)
        return RecomputeResult(self._rules.version, seen, changed, complete=not more)

    def _record(self, incidents: IncidentRepository, changes: Sequence[PriorityChange]) -> None:
        for change in changes:
            incidents.insert_event(
                change.incident_id,
                kind=EventKind.STATUS_CHANGE,
                actor=Actor.SYSTEM,
                evidence={
                    "reason": RULES_RECOMPUTED,
                    "rules_version": self._rules.version,
                    "priority_from": change.before,
                    "priority_to": change.after,
                },
            )
