"""Placeholder placement until Features 5 (merging) and 6 (priority) replace it.

Every report becomes its own incident, and every incident stays unranked: priority NULL
with no reasons, which the map shows as "Not ranked yet" (contracts R12). Never 0, which
would read as a real Low score that no rule produced.
"""

import uuid
from collections.abc import Sequence
from typing import Final

from sqlalchemy.orm import Session

from app.domain.enums import Actor, EventKind
from app.domain.placement import MergeManager, PlacementResult, PriorityManager
from app.repositories.extraction_repository import ExtractionRepository
from app.repositories.incident_repository import IncidentRepository

MIN_RADIUS_M: Final = 10.0


class DefaultIncidentPipeline:
    def __init__(self, merge: MergeManager, priority: PriorityManager) -> None:
        self._merge = merge
        self._priority = priority

    def place_report(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult:
        result = self._merge.place(session, report_id, extraction_id)
        if not result.already_placed:
            self._priority.recalculate(session, [result.incident_id])
        return result


class StandaloneMergeManager:
    def place(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult:
        incidents = IncidentRepository(session)
        existing = incidents.active_incident_for_report(report_id)
        if existing is not None:
            return PlacementResult(
                incident_id=existing, event_kind=EventKind.CREATE, already_placed=True
            )

        damage_type = None
        if extraction_id is not None:
            extraction = ExtractionRepository(session).by_id(extraction_id)
            if extraction is None:
                raise LookupError(f"No succeeded extraction {extraction_id}")
            damage_type = extraction.output.damage_type.value
        location = incidents.effective_location(report_id)
        radius_m = None
        if location is not None:
            radius_m = max(location.accuracy_m or 0.0, MIN_RADIUS_M)

        incident_id = incidents.insert_incident(
            damage_type=damage_type,
            centroid=None if location is None else location.point,
            radius_m=radius_m,
            report_count=1,
        )
        reason = "standalone_placeholder" if extraction_id is not None else "unclassified"
        event_id = incidents.insert_event(
            incident_id, kind=EventKind.CREATE, actor=Actor.SYSTEM, evidence={"reason": reason}
        )
        incidents.insert_link(report_id, incident_id, added_by_event_id=event_id)
        return PlacementResult(
            incident_id=incident_id, event_kind=EventKind.CREATE, already_placed=False
        )


class NoopPriorityManager:
    def recalculate(self, session: Session, incident_ids: Sequence[uuid.UUID]) -> None:
        IncidentRepository(session).set_priority(incident_ids, priority=None, reasons=[])
