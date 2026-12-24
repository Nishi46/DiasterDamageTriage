"""The week-2 checkpoint through the real wiring (`build_worker`): queue, extraction with
fake providers, then the merge engine."""

import copy
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import JobStatus
from app.extraction.providers.base import ModelRequest
from app.models.incidents import Incident, IncidentEvent, IncidentReport
from tests.extraction.fakes import VALID_OUTPUT, FakeVisionModel
from tests.extraction.harness import GEMINI
from tests.merge.helpers import TOWN, ewkt, metres_east
from tests.test_worker_e2e import Rig

T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
TREE_TEXT = "Big oak down across Main St"
DEER_TEXT = "A deer on my lawn"
MODEL_CALLS = 4  # more than any test here makes


def _answer(request: ModelRequest) -> str:
    output: dict[str, Any] = copy.deepcopy(VALID_OUTPUT)
    if DEER_TEXT in request.user:
        output["confidence"] = 0.1  # the model isn't sure this is damage at all
    return json.dumps(output)


@pytest.fixture
def rig(session_factory: sessionmaker[Session]) -> Iterator[Rig]:
    made = Rig(
        session_factory,
        Settings(_env_file=None, gemini_api_key="test-key", worker_id="worker-merge-e2e"),
        model=FakeVisionModel([_answer] * MODEL_CALLS, model_name=GEMINI),
    )
    yield made
    made.close()


def _submit(rig: Rig, metres: float, minutes: float, text: str) -> Any:
    return rig.submit(
        text=text,
        location=ewkt(metres_east(TOWN, metres)),
        received_at=T0 + timedelta(minutes=minutes),
    )


def _incident_of(session: Session, report_id: Any) -> Incident:
    incident = session.scalars(
        select(Incident)
        .join(IncidentReport, IncidentReport.incident_id == Incident.id)
        .where(IncidentReport.report_id == report_id, IncidentReport.deleted_at.is_(None))
    ).one()
    return incident


def test_two_reports_of_one_tree_become_one_incident(
    rig: Rig, session_factory: sessionmaker[Session]
) -> None:
    first = _submit(rig, 0, 0, TREE_TEXT)
    rig.run_until_idle()
    second = _submit(rig, 8, 4, TREE_TEXT)
    rig.run_until_idle()

    assert [rig.job(r).status for r in (first, second)] == [JobStatus.DONE] * 2
    with session_factory() as session:
        incident = _incident_of(session, first)
        assert _incident_of(session, second).id == incident.id
        assert incident.report_count == 2
        kinds = session.scalars(
            select(IncidentEvent.kind).where(IncidentEvent.incident_id == incident.id)
        ).all()
        assert sorted(kinds) == ["create", "merge"]


def test_low_confidence_report_stays_unclassified(
    rig: Rig, session_factory: sessionmaker[Session]
) -> None:
    tree = _submit(rig, 0, 0, TREE_TEXT)
    rig.run_until_idle()
    deer = _submit(rig, 3, 1, DEER_TEXT)
    rig.run_until_idle()

    with session_factory() as session:
        own = _incident_of(session, deer)
        assert own.id != _incident_of(session, tree).id
        assert own.damage_type is None
        assert own.report_count == 1
