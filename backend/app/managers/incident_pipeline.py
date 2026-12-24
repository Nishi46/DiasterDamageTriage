"""The worker's hand-off to incident placement (Feature 3 spec, "Hand-off")."""

import uuid

from sqlalchemy.orm import Session

from app.domain.placement import PlacementResult
from app.managers.placement_protocols import MergeManager


class DefaultIncidentPipeline:
    """Delegates to the merge manager, which also calls priority (contracts R13): split and
    undo don't go through the pipeline, and an absorption changes more than one incident."""

    def __init__(self, merge: MergeManager) -> None:
        self.merge = merge

    def place_report(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult:
        return self.merge.place(session, report_id, extraction_id)
