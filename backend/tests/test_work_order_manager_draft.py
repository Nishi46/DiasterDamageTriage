"""`WorkOrderManager.draft` and `read` (Feature 8, task 13; algorithm note 1)."""

import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import ApiError
from app.domain import error_codes
from app.domain.enums import (
    DescriptionSource,
    EventKind,
    ExtractionPauseReason,
    IncidentStatus,
    WorkOrderStatus,
)
from app.domain.work_orders import StaleReason
from app.extraction.providers.base import ModelRequest, ModelUnavailable
from app.repositories.extraction_pause_repository import ExtractionPauseRepository
from tests.extraction.fakes import FakeVisionModel
from tests.factories import make_work_order, make_work_order_llm_call
from tests.work_order_helpers import (
    ACTOR,
    MAPLE,
    bump_incident,
    count_orders,
    incident_version,
    llm_calls,
    make_work_order_manager,
    seed_open,
    spec,
    work_order_events,
)

LLM_TEXT = "A large oak is down across Maple near the school. Bring traffic control."


def _earlier_today() -> datetime:
    """Two minutes ago, or midnight UTC if that is later, so the calls count today but
    not in the last minute."""
    now = datetime.now(UTC)
    return max(now - timedelta(minutes=2), now.replace(hour=0, minute=0, second=0, microsecond=0))


def _llm() -> FakeVisionModel:
    return FakeVisionModel([{"description": LLM_TEXT}], model_name="gemini-test")


def test_a_draft_copies_the_incident_and_writes_an_event(session: Session) -> None:
    incident_id = seed_open(
        session,
        reasons=[{"code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 25}],
    )
    version = incident_version(session, incident_id)

    outcome = make_work_order_manager(session).draft(incident_id, actor_name=ACTOR)

    record = outcome.view.record
    assert outcome.created is True
    assert record.status is WorkOrderStatus.DRAFT
    assert record.incident_version == version
    assert record.incident_report_count == 1
    assert record.title == f"Fallen tree — {MAPLE} (1 report)"
    assert record.priority == 60
    assert record.priority_reasons[0]["code"] == "ROAD_BLOCKED"
    assert record.hazards.road_blocked is True
    assert record.location is not None
    assert record.radius_m == 25.0
    assert record.location_note == MAPLE
    assert record.crew_type == "tree_crew"
    assert record.equipment == ("chainsaw", "chipper", "cones", "detour signs")
    assert "Set up traffic control before work starts." in record.safety_notes
    assert record.description_source is DescriptionSource.TEMPLATE
    assert outcome.view.staleness.is_stale is False
    assert outcome.view.crew_options[0].value == "tree_crew"
    events = work_order_events(session, incident_id)
    assert [e.kind for e in events] == [EventKind.WORK_ORDER_DRAFTED.value]
    assert events[0].actor == "dispatcher"
    assert events[0].evidence == {
        "work_order_id": str(record.id),
        "actor_name": ACTOR,
        "description_source": "template",
    }
    # Work order events never bump the incident (spec: they'd make their own draft stale).
    assert incident_version(session, incident_id) == version


def test_read_returns_the_view_with_the_incident_now(session: Session) -> None:
    incident_id = seed_open(session)
    manager = make_work_order_manager(session)
    drafted = manager.draft(incident_id, actor_name=ACTOR).view.record

    view = manager.read(drafted.id)

    assert view.record.id == drafted.id
    assert view.staleness.is_stale is False
    assert view.incident is not None
    assert view.incident.snapshot.id == incident_id
    assert view.incident.snapshot.report_count == 1
    assert view.incident.hazards.road_blocked is True


def test_read_of_a_missing_order_is_404(session: Session) -> None:
    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session).read(uuid.uuid4())
    assert caught.value.code == error_codes.WORK_ORDER_NOT_FOUND
    assert caught.value.status == HTTPStatus.NOT_FOUND


def test_an_existing_draft_is_returned_without_a_new_event(session: Session) -> None:
    incident_id = seed_open(session)
    model = _llm()
    first = make_work_order_manager(session).draft(incident_id, actor_name=ACTOR)

    again = make_work_order_manager(session, model).draft(incident_id, actor_name="Ana")

    assert again.created is False
    assert again.view.record.id == first.view.record.id
    assert len(work_order_events(session, incident_id)) == 1
    assert model.calls == []


def test_a_missing_incident_is_404(session: Session) -> None:
    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session).draft(uuid.uuid4(), actor_name=ACTOR)
    assert caught.value.code == error_codes.INCIDENT_NOT_FOUND
    assert caught.value.status == HTTPStatus.NOT_FOUND


@pytest.mark.parametrize("status", [IncidentStatus.CLOSED, IncidentStatus.MERGED])
def test_a_closed_or_merged_incident_is_not_open(session: Session, status: IncidentStatus) -> None:
    incident_id = seed_open(session, status=status)

    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session).draft(incident_id, actor_name=ACTOR)

    assert caught.value.code == error_codes.INCIDENT_NOT_OPEN
    assert caught.value.status == HTTPStatus.CONFLICT
    assert count_orders(session, incident_id) == 0


def test_an_approved_order_at_the_current_version_blocks_drafting(session: Session) -> None:
    incident_id = seed_open(session)
    version = incident_version(session, incident_id)
    session.add(
        make_work_order(incident_id, status=WorkOrderStatus.APPROVED, incident_version=version)
    )
    session.commit()

    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session).draft(incident_id, actor_name=ACTOR)
    assert caught.value.code == error_codes.WORK_ORDER_ALREADY_APPROVED
    assert caught.value.status == HTTPStatus.CONFLICT

    bump_incident(session, incident_id)
    outcome = make_work_order_manager(session).draft(incident_id, actor_name=ACTOR)
    assert outcome.created is True


def test_the_llm_writes_the_description_and_the_call_is_recorded(session: Session) -> None:
    incident_id = seed_open(session)

    outcome = make_work_order_manager(session, _llm(), gemini_api_key="k").draft(
        incident_id, actor_name=ACTOR
    )

    record = outcome.view.record
    assert record.description_source is DescriptionSource.LLM
    assert record.description == LLM_TEXT
    assert record.description_model == "gemini-test"
    assert record.prompt_version == "wo-v1"
    calls = llm_calls(session)
    assert [(c.outcome, c.incident_id, c.gemini_calls) for c in calls] == [
        ("succeeded", incident_id, 1)
    ]
    assert work_order_events(session, incident_id)[0].evidence["description_source"] == "llm"


def test_model_error_uses_template_and_records_call(session: Session) -> None:
    """Edge 1."""
    incident_id = seed_open(session)
    model = FakeVisionModel([ModelUnavailable("timed out", model="gemini-test")])

    outcome = make_work_order_manager(session, model).draft(incident_id, actor_name=ACTOR)

    assert outcome.view.record.description_source is DescriptionSource.TEMPLATE
    assert [(c.outcome, c.error) for c in llm_calls(session)] == [
        ("model_error", "NO_MODEL_AVAILABLE")
    ]


def test_use_llm_false_forces_the_template(session: Session) -> None:
    incident_id = seed_open(session)
    model = _llm()

    outcome = make_work_order_manager(session, model, work_order_use_llm=False).draft(
        incident_id, actor_name=ACTOR
    )

    assert outcome.view.record.description_source is DescriptionSource.TEMPLATE
    assert model.calls == []


@pytest.mark.parametrize("reason", list(ExtractionPauseReason))
def test_paused_for_daily_budget_uses_template_without_calling(
    session: Session, reason: ExtractionPauseReason
) -> None:
    incident_id = seed_open(session)
    ExtractionPauseRepository(session).set_paused(reason, datetime.now(UTC) + timedelta(hours=1))
    session.commit()
    model = _llm()

    outcome = make_work_order_manager(session, model).draft(incident_id, actor_name=ACTOR)

    assert outcome.view.record.description_source is DescriptionSource.TEMPLATE
    assert model.calls == []
    assert llm_calls(session) == []


def test_reserve_reached_uses_template(session: Session) -> None:
    incident_id = seed_open(session)
    # Budget 200 - reserve 20, spent outside the per-minute window.
    session.add(make_work_order_llm_call(gemini_calls=180, created_at=_earlier_today()))
    session.commit()
    model = _llm()

    # The same high per-minute limit as below, so only the daily reserve can refuse.
    outcome = make_work_order_manager(session, model, gemini_rpm=100_000).draft(
        incident_id, actor_name=ACTOR
    )

    assert outcome.view.record.description_source is DescriptionSource.TEMPLATE
    assert model.calls == []


def test_one_call_below_the_reserve_still_calls(session: Session) -> None:
    incident_id = seed_open(session)
    session.add(make_work_order_llm_call(gemini_calls=179, created_at=_earlier_today()))
    session.commit()
    model = _llm()

    # A high per-minute limit keeps this about the daily reserve: the row is seeded from
    # Python's clock, which can drift into the database's last-minute window, and just
    # after midnight UTC `_earlier_today` is inside that window.
    outcome = make_work_order_manager(session, model, gemini_rpm=100_000).draft(
        incident_id, actor_name=ACTOR
    )

    assert outcome.view.record.description_source is DescriptionSource.LLM


def test_an_unclassified_incident_drafts_with_an_assessment_crew(session: Session) -> None:
    incident_id = seed_open(session, damage_type=None)

    record = make_work_order_manager(session).draft(incident_id, actor_name=ACTOR).view.record

    assert record.crew_type == "assessment_crew"
    assert record.damage_type is None
    assert record.title.startswith("Unclassified damage — ")


def test_unlocated_incident_drafts_with_null_location(session: Session) -> None:
    """Edge 10."""
    incident_id = seed_open(session, centroid=None, radius_m=None)

    record = make_work_order_manager(session).draft(incident_id, actor_name=ACTOR).view.record

    assert record.location is None
    assert record.location_note == MAPLE
    assert record.safety_notes[-1].startswith("Location needs confirming")


def test_people_in_danger_still_drafts(session: Session) -> None:
    """Edge 12: a non-emergency follow-up is still allowed; the page shows the 911 notice."""
    incident_id = seed_open(session, reports=(spec(people_in_danger=True),))

    outcome = make_work_order_manager(session).draft(incident_id, actor_name=ACTOR)

    assert outcome.created is True
    assert outcome.view.incident is not None
    assert outcome.view.incident.people_in_danger is True


def test_a_merge_during_the_call_makes_the_draft_stale_at_once(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    incident_id = seed_open(session)

    def merge_lands(request: ModelRequest) -> str:
        with session_factory() as other:
            bump_incident(other, incident_id)
        return json.dumps({"description": LLM_TEXT})

    outcome = make_work_order_manager(session, FakeVisionModel([merge_lands])).draft(
        incident_id, actor_name=ACTOR
    )

    assert outcome.created is True
    assert outcome.view.staleness.reason is StaleReason.INCIDENT_CHANGED


def test_a_close_during_the_call_is_409_but_the_call_stays_counted(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    incident_id = seed_open(session)

    def close_lands(request: ModelRequest) -> str:
        with session_factory() as other:
            bump_incident(
                other, incident_id, status=IncidentStatus.CLOSED.value, closed_reason="resolved"
            )
        return json.dumps({"description": LLM_TEXT})

    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session, FakeVisionModel([close_lands])).draft(
            incident_id, actor_name=ACTOR
        )

    assert caught.value.code == error_codes.INCIDENT_NOT_OPEN
    assert count_orders(session, incident_id) == 0
    assert [c.outcome for c in llm_calls(session)] == ["succeeded"]


def test_template_draft_is_fast(session: Session) -> None:
    incident_id = seed_open(session)
    manager = make_work_order_manager(session)

    started = time.perf_counter()
    manager.draft(incident_id, actor_name=ACTOR)

    assert time.perf_counter() - started < 0.5


def test_already_approved_is_checked_before_the_model_is_called(session: Session) -> None:
    incident_id = seed_open(session)
    session.add(
        make_work_order(
            incident_id,
            status=WorkOrderStatus.APPROVED,
            incident_version=incident_version(session, incident_id),
        )
    )
    session.commit()
    model = _llm()

    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session, model).draft(incident_id, actor_name=ACTOR)

    assert caught.value.code == error_codes.WORK_ORDER_ALREADY_APPROVED
    assert model.calls == []
    assert llm_calls(session) == []


def test_an_approval_during_the_call_is_caught_under_the_lock(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    """The incident changes and its new version is approved while the model writes: the
    check under the incident lock uses the locked version and refuses the draft."""
    incident_id = seed_open(session)

    def approve_lands(request: ModelRequest) -> str:
        with session_factory() as other:
            bump_incident(other, incident_id)
            other.add(
                make_work_order(
                    incident_id,
                    status=WorkOrderStatus.APPROVED,
                    incident_version=incident_version(other, incident_id),
                )
            )
            other.commit()
        return json.dumps({"description": LLM_TEXT})

    with pytest.raises(ApiError) as caught:
        make_work_order_manager(session, FakeVisionModel([approve_lands])).draft(
            incident_id, actor_name=ACTOR
        )

    assert caught.value.code == error_codes.WORK_ORDER_ALREADY_APPROVED
    assert count_orders(session, incident_id) == 1  # only the approved one
    assert work_order_events(session, incident_id) == []
