"""`place` joins an incident or creates one, naming the check the nearest member failed."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.domain.enums import EventKind, IncidentStatus
from app.domain.merge import MemberMatch, MergeThresholds, PlacementInput
from app.managers.merge_manager import SpatialMergeManager
from app.models.incidents import Incident
from app.repositories.merge_repository import MergeRepository
from tests.merge.helpers import (
    TOWN,
    SpyPriority,
    block,
    events,
    incident_row,
    make_manager,
    metres_east,
    place_report,
    similar_vector,
    unit_vector,
)

T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
BASE = unit_vector(11)


def _first(session: Session, manager: SpatialMergeManager, **kwargs: Any) -> uuid.UUID:
    return place_report(session, manager, embedding=BASE, received_at=T0, **kwargs).incident_id


def test_close_similar_recent_report_joins(session: Session) -> None:
    manager, spy = make_manager()
    first = place_report(session, manager, embedding=BASE, received_at=T0)
    spy.calls.clear()

    second = place_report(
        session,
        manager,
        at=metres_east(TOWN, 40),
        received_at=T0 + timedelta(minutes=10),
        embedding=similar_vector(BASE, 0.9, seed=12),
    )

    assert second.incident_id == first.incident_id
    assert second.result.event_kind is EventKind.MERGE
    incident = incident_row(session, first.incident_id)
    assert incident.report_count == 2
    assert incident.version == 2
    merge = events(session, first.incident_id)[-1]
    assert merge.kind == "merge"
    assert merge.actor == "system"
    evidence = merge.evidence
    assert evidence["report_ids"] == [str(second.report_id)]
    assert evidence["report_id"] == str(second.report_id)
    assert evidence["absorbed_incident_id"] is None
    assert evidence["matched_report_id"] == str(first.report_id)
    assert evidence["distance_m"] == pytest.approx(40, abs=0.5)
    assert evidence["similarity"] == pytest.approx(0.9, abs=1e-5)
    assert evidence["time_gap_s"] == pytest.approx(600)
    assert evidence["candidate_count"] == 1
    assert evidence["runner_up"] is None
    assert evidence["thresholds"] == {
        "max_distance_m": 150.0,
        "time_window_h": 12.0,
        "min_similarity": 0.75,
        "min_confidence": 0.4,
        "allow_incident_merge": True,
    }
    assert spy.calls == [[first.incident_id]]


@pytest.mark.parametrize(
    ("second", "failed_check"),
    [
        ({"at": metres_east(TOWN, 400)}, "distance"),
        ({"damage_type": "flooding"}, "damage_type"),
        ({"received_at": T0 + timedelta(hours=20)}, "time_window"),
        ({"embedding": similar_vector(BASE, 0.5, seed=13)}, "similarity"),
        ({"embedding_model": "gemini-embedding-002"}, "embedding_model"),
    ],
)
def test_a_failed_check_creates_a_new_incident(
    session: Session, second: dict[str, Any], failed_check: str
) -> None:
    manager, _ = make_manager()
    first_id = _first(session, manager)
    kwargs: dict[str, Any] = {"embedding": BASE, "received_at": T0} | second

    placed = place_report(session, manager, **kwargs)

    assert placed.incident_id != first_id
    [event] = events(session, placed.incident_id)
    assert event.kind == "create"
    assert event.evidence["reason"] == "no_candidate"
    rejected = event.evidence["nearest_rejected"]
    assert rejected["incident_id"] == str(first_id)
    assert rejected["failed_check"] == failed_check
    assert set(rejected) == {
        "incident_id",
        "failed_check",
        "distance_m",
        "similarity",
        "time_gap_s",
    }


def test_twenty_hours_apart_by_received_at_does_not_merge(session: Session) -> None:
    # Both rows are created now; only received_at differs (contracts R3).
    manager, _ = make_manager()
    first_id = _first(session, manager)

    placed = place_report(session, manager, embedding=BASE, received_at=T0 + timedelta(hours=20))

    assert placed.incident_id != first_id


def test_mismatched_embedding_model_does_not_merge(session: Session) -> None:
    manager, _ = make_manager()
    first_id = _first(session, manager, embedding_model="gemini-embedding-002")

    placed = place_report(session, manager, embedding=BASE, received_at=T0)

    assert placed.incident_id != first_id


def test_a_blocked_pair_does_not_merge(session: Session) -> None:
    manager, _ = make_manager()
    first = place_report(session, manager, embedding=BASE, received_at=T0)
    from tests.merge.helpers import add_report

    added = add_report(session, embedding=BASE, received_at=T0)
    block(session, first.report_id, added.report_id)

    result = manager.place(session, added.report_id, added.extraction_id)

    assert result.incident_id != first.incident_id
    [event] = events(session, result.incident_id)
    assert event.evidence["nearest_rejected"]["failed_check"] == "blocked"


def test_closed_incident_is_not_a_candidate(session: Session) -> None:
    manager, _ = make_manager()
    first_id = _first(session, manager)
    session.execute(
        update(Incident)
        .where(Incident.id == first_id)
        .values(status=IncidentStatus.CLOSED, closed_reason="resolved")
    )

    placed = place_report(session, manager, embedding=BASE, received_at=T0)

    assert placed.incident_id != first_id
    [event] = events(session, placed.incident_id)
    assert event.evidence["nearest_rejected"] is None


class ClosesAfterSearch(MergeRepository):
    """Closes every candidate right after the search, as a dispatcher could before the
    row lock (closing takes only row locks under R1)."""

    def nearby_members(
        self, report: PlacementInput, thresholds: MergeThresholds
    ) -> list[MemberMatch]:
        found = super().nearby_members(report, thresholds)
        for match in found:
            self._session.execute(
                update(Incident)
                .where(Incident.id == match.incident_id)
                .values(status=IncidentStatus.CLOSED, closed_reason="resolved")
            )
        return found


def test_candidate_closed_between_search_and_lock_is_dropped(session: Session) -> None:
    from app.config import Settings

    manager, _ = make_manager()
    first_id = _first(session, manager)
    racing = SpatialMergeManager(Settings(_env_file=None), SpyPriority(), reads=ClosesAfterSearch)

    placed = place_report(session, racing, embedding=BASE, received_at=T0)

    assert placed.incident_id != first_id
    assert placed.result.event_kind is EventKind.CREATE
    [event] = events(session, placed.incident_id)
    assert event.evidence["reason"] == "no_candidate"


def test_identical_resubmission_merges(session: Session) -> None:
    manager, _ = make_manager()
    first_id = _first(session, manager)

    placed = place_report(session, manager, embedding=BASE, received_at=T0)

    assert placed.incident_id == first_id
    assert events(session, first_id)[-1].evidence["similarity"] == pytest.approx(1.0, abs=1e-5)


def test_chain_along_street_joins_by_nearest_member(session: Session) -> None:
    # Three reports 120 m apart in a line: the third is 240 m from the first.
    manager, _ = make_manager()
    first_id = _first(session, manager)
    place_report(session, manager, at=metres_east(TOWN, 120), embedding=BASE, received_at=T0)

    third = place_report(
        session, manager, at=metres_east(TOWN, 240), embedding=BASE, received_at=T0
    )

    assert third.incident_id == first_id
    assert incident_row(session, first_id).report_count == 3
