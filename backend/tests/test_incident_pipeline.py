"""The worker's hand-off: `DefaultIncidentPipeline` only delegates to the merge manager,
which places the report and calls priority itself (contracts R13)."""

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.enums import Actor, EventKind
from app.domain.merge import SplitResult, UndoResult
from app.domain.placement import PlacementResult
from app.managers.incident_pipeline import DefaultIncidentPipeline
from app.models.incidents import Incident, IncidentEvent, IncidentReport
from tests.merge.helpers import add_report, events, incident_row, make_manager


def _pipeline() -> DefaultIncidentPipeline:
    manager, _ = make_manager()
    return DefaultIncidentPipeline(manager)


def _count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_classified_report_becomes_an_incident(session: Session) -> None:
    added = add_report(session, damage_type="flooding", accuracy_m=25.0)

    result = _pipeline().place_report(session, added.report_id, added.extraction_id)

    assert result.already_placed is False
    assert result.event_kind is EventKind.CREATE
    incident = incident_row(session, result.incident_id)
    assert incident.damage_type == "flooding"
    assert incident.radius_m == 25.0
    assert incident.report_count == 1
    assert incident.version == 1
    [event] = events(session, incident.id)
    assert (event.kind, event.actor) == ("create", "system")
    link = session.scalars(select(IncidentReport)).one()
    assert (link.report_id, link.added_by_event_id) == (added.report_id, event.id)


def test_unclassified_placement(session: Session) -> None:
    added = add_report(session, extraction=False)

    result = _pipeline().place_report(session, added.report_id, None)

    assert incident_row(session, result.incident_id).damage_type is None
    [event] = events(session, result.incident_id)
    assert event.evidence["reason"] == "unclassified"


def test_already_placed_writes_nothing(session: Session) -> None:
    added = add_report(session)
    first = _pipeline().place_report(session, added.report_id, added.extraction_id)

    second = _pipeline().place_report(session, added.report_id, added.extraction_id)

    assert second.already_placed is True
    assert second.incident_id == first.incident_id
    assert (_count(session, Incident), _count(session, IncidentEvent)) == (1, 1)


class CountingMerge:
    def __init__(self) -> None:
        self.calls = 0

    def place(
        self, session: Session, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementResult:
        self.calls += 1
        return PlacementResult(
            incident_id=uuid.uuid4(), event_kind=EventKind.CREATE, already_placed=False
        )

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
        raise AssertionError("the pipeline never splits")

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
        raise AssertionError("the pipeline never undoes")


def test_pipeline_calls_place_once_and_nothing_else(session: Session) -> None:
    merge = CountingMerge()

    DefaultIncidentPipeline(merge).place_report(session, uuid.uuid4(), None)

    assert merge.calls == 1
    assert _count(session, Incident) == 0


def test_pipeline_never_commits(session: Session) -> None:
    added = add_report(session, extraction=False)
    session.commit()

    _pipeline().place_report(session, added.report_id, None)
    session.rollback()

    assert _count(session, Incident) == 0
