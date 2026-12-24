"""MergeRepository: the candidate reads behind `place` (real PostGIS and pgvector)."""

import dataclasses
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.config import Settings
from app.domain.enums import ExtractionStatus, IncidentStatus
from app.domain.merge import MergeThresholds, PlacementInput
from app.models.incidents import Incident, IncidentReport
from app.models.reports import Report
from app.repositories.merge_repository import MergeRepository
from tests.factories import make_extraction
from tests.merge.helpers import (
    TOWN,
    Added,
    block,
    group,
    metres_east,
    similar_vector,
    unit_vector,
)
from tests.merge.helpers import add_report as _add_report

T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
BASE = unit_vector(1)
THRESHOLDS = MergeThresholds.from_settings(Settings(_env_file=None))


def add_report(session: Session, **kwargs: Any) -> Added:
    """Members are received at T0 unless a test says otherwise, inside the time window."""
    kwargs.setdefault("received_at", T0)
    return _add_report(session, **kwargs)


def _input(session: Session, added: Added) -> PlacementInput:
    found = MergeRepository(session).placement_input(added.report_id, added.extraction_id)
    assert found is not None
    return found


def _new(session: Session, **kwargs: object) -> PlacementInput:
    return _input(session, add_report(session, embedding=BASE, received_at=T0, **kwargs))


def test_placement_input_reads_the_view_and_the_extraction(session: Session) -> None:
    added = add_report(session, at=TOWN, received_at=T0, confidence=0.7, accuracy_m=12.0)

    found = _input(session, added)

    assert found.location is not None
    assert found.location.lon == pytest.approx(TOWN.lon)
    assert found.location.lat == pytest.approx(TOWN.lat)
    assert found.accuracy_m == 12.0
    assert found.received_at == T0
    assert found.damage_type == "fallen_tree"
    assert found.confidence == 0.7
    assert found.embedding_model == "gemini-embedding-001"
    assert found.has_embedding is True


def test_placement_input_of_a_soft_deleted_report_has_no_location(session: Session) -> None:
    added = add_report(session)
    session.execute(update(Report).where(Report.id == added.report_id).values(deleted_at=T0))

    assert _input(session, added).location is None


def test_placement_input_without_extraction(session: Session) -> None:
    added = add_report(session, extraction=False)

    found = MergeRepository(session).placement_input(added.report_id, None)

    assert found is not None
    assert found.damage_type is None
    assert found.has_embedding is False


def test_nearby_member_carries_distance_gap_type_model_and_similarity(session: Session) -> None:
    member = add_report(
        session,
        at=metres_east(TOWN, 40),
        received_at=T0 - timedelta(minutes=10),
        embedding=similar_vector(BASE, 0.9, seed=2),
    )
    incident_id = group(session, [member.report_id])
    me = _new(session)

    [match] = MergeRepository(session).nearby_members(me, THRESHOLDS)

    assert match.incident_id == incident_id
    assert match.report_id == member.report_id
    assert match.distance_m == pytest.approx(40, abs=0.5)
    assert match.time_gap_s == pytest.approx(600)
    assert match.same_type is True
    assert match.same_model is True
    assert match.similarity == pytest.approx(0.9, abs=1e-5)
    assert match.pair_blocked is False


def test_members_of_any_type_are_returned_with_same_type_false(session: Session) -> None:
    member = add_report(session, damage_type="flooding", embedding=BASE)
    group(session, [member.report_id], damage_type="flooding")

    [match] = MergeRepository(session).nearby_members(_new(session), THRESHOLDS)

    assert match.same_type is False


def test_beyond_the_distance_is_not_nearby(session: Session) -> None:
    member = add_report(session, at=metres_east(TOWN, 400), embedding=BASE)
    group(session, [member.report_id])

    assert MergeRepository(session).nearby_members(_new(session), THRESHOLDS) == []


@pytest.mark.parametrize("status", [IncidentStatus.MERGED, IncidentStatus.CLOSED])
def test_only_open_incidents_count(session: Session, status: IncidentStatus) -> None:
    member = add_report(session, embedding=BASE)
    group(session, [member.report_id], status=status)

    assert MergeRepository(session).nearby_members(_new(session), THRESHOLDS) == []


def test_soft_deleted_incidents_and_links_are_excluded(session: Session) -> None:
    gone_incident = add_report(session, embedding=BASE)
    group(session, [gone_incident.report_id], deleted_at=T0)
    gone_link = add_report(session, embedding=BASE)
    incident_id = group(session, [gone_link.report_id])
    session.execute(
        update(IncidentReport)
        .where(IncidentReport.incident_id == incident_id)
        .values(deleted_at=T0, removed_by_event_id=incident_id)
    )

    assert MergeRepository(session).nearby_members(_new(session), THRESHOLDS) == []


def test_a_member_without_a_location_is_not_nearby(session: Session) -> None:
    member = add_report(session, at=None, embedding=BASE)
    group(session, [member.report_id])

    assert MergeRepository(session).nearby_members(_new(session), THRESHOLDS) == []


def test_members_current_extraction_is_the_newest_succeeded(session: Session) -> None:
    # The original row is 0.5 similar; a newer succeeded row is identical; a newest failed
    # row is ignored.
    member = add_report(session, embedding=similar_vector(BASE, 0.5, seed=3), received_at=T0)
    session.add(
        make_extraction(
            member.report_id,
            prompt_version="v2",
            embedding=BASE,
            created_at=datetime.now(UTC) + timedelta(minutes=1),
        )
    )
    session.add(
        make_extraction(
            member.report_id,
            status=ExtractionStatus.FAILED,
            prompt_version="v3",
            damage_type=None,
            severity=None,
            embedding=None,
            embedding_model=None,
            error="MODEL_ERROR",
            created_at=datetime.now(UTC) + timedelta(minutes=2),
        )
    )
    session.flush()
    group(session, [member.report_id])

    [match] = MergeRepository(session).nearby_members(_new(session), THRESHOLDS)

    assert match.similarity == pytest.approx(1.0, abs=1e-5)


def test_other_embedding_model_has_no_similarity(session: Session) -> None:
    member = add_report(session, embedding=BASE, embedding_model="gemini-embedding-002")
    group(session, [member.report_id])

    [match] = MergeRepository(session).nearby_members(_new(session), THRESHOLDS)

    assert match.same_model is False
    assert match.similarity is None


def test_a_member_without_an_extraction_has_no_similarity(session: Session) -> None:
    member = add_report(session, extraction=False)
    group(session, [member.report_id], damage_type=None)

    [match] = MergeRepository(session).nearby_members(_new(session), THRESHOLDS)

    assert match.same_type is False
    assert match.same_model is False
    assert match.similarity is None


def test_time_gap_uses_received_at(session: Session) -> None:
    # Created at the same moment, but received 2 hours apart.
    member = add_report(session, embedding=BASE, received_at=T0 - timedelta(hours=2))
    group(session, [member.report_id])

    [match] = MergeRepository(session).nearby_members(_new(session), THRESHOLDS)

    assert match.time_gap_s == pytest.approx(2 * 3600)


@pytest.mark.parametrize("direction", [-1, 1])
def test_members_outside_the_time_window_by_received_at_are_not_candidates(
    session: Session, direction: int
) -> None:
    window = timedelta(hours=THRESHOLDS.time_window_h)
    outside = add_report(
        session, embedding=BASE, received_at=T0 + direction * (window + timedelta(seconds=1))
    )
    edge = add_report(session, embedding=BASE, received_at=T0 + direction * window)
    group(session, [outside.report_id])
    edge_id = group(session, [edge.report_id])
    me = _new(session)

    [match] = MergeRepository(session).nearby_members(me, THRESHOLDS)

    assert match.incident_id == edge_id
    # The nearest member still reports the out-of-window one, for the evidence.
    assert MergeRepository(session).nearest_member(me) is not None


def test_more_candidates_than_the_limit_keeps_the_nearest(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    distances = [50, 10, 40, 20, 30]
    for metres in distances:
        member = add_report(session, at=metres_east(TOWN, metres), embedding=BASE)
        group(session, [member.report_id])
    limited = dataclasses.replace(THRESHOLDS, max_candidates=3)

    matches = MergeRepository(session).nearby_members(_new(session), limited)

    assert [round(m.distance_m) for m in matches] == [10, 20, 30]
    # The cap applies before the type and similarity checks, so hitting it is logged.
    assert "MERGE_MAX_CANDIDATES" in caplog.text


def test_fewer_candidates_than_the_limit_logs_nothing(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    member = add_report(session, embedding=BASE)
    group(session, [member.report_id])

    MergeRepository(session).nearby_members(_new(session), THRESHOLDS)

    assert "MERGE_MAX_CANDIDATES" not in caplog.text


@pytest.mark.parametrize("member_first", [True, False])
def test_a_block_is_found_whichever_way_round(session: Session, member_first: bool) -> None:
    member = add_report(session, embedding=BASE)
    group(session, [member.report_id])
    me = _new(session)
    pair = (member.report_id, me.report_id) if member_first else (me.report_id, member.report_id)
    block(session, *pair)

    [match] = MergeRepository(session).nearby_members(me, THRESHOLDS)

    assert match.pair_blocked is True


def test_nearest_member_beyond_the_radius(session: Session) -> None:
    near = add_report(session, at=metres_east(TOWN, 400), embedding=BASE)
    far = add_report(session, at=metres_east(TOWN, 900), embedding=BASE)
    closed = add_report(session, at=metres_east(TOWN, 200), embedding=BASE)
    near_id = group(session, [near.report_id])
    group(session, [far.report_id])
    group(session, [closed.report_id], status=IncidentStatus.CLOSED)

    match = MergeRepository(session).nearest_member(_new(session))

    assert match is not None
    assert match.incident_id == near_id
    assert match.distance_m == pytest.approx(400, abs=2)


def test_nearest_member_with_no_open_incidents(session: Session) -> None:
    assert MergeRepository(session).nearest_member(_new(session)) is None


def test_incidents_blocked_with_any_member(session: Session) -> None:
    near, far = add_report(session), add_report(session, at=metres_east(TOWN, 900))
    other = add_report(session)
    blocked_id = group(session, [near.report_id, far.report_id])
    free_id = group(session, [other.report_id])
    me = _new(session)
    block(session, far.report_id, me.report_id)

    blocked = MergeRepository(session).incidents_blocked_with(me.report_id, [blocked_id, free_id])

    assert blocked == {blocked_id}


def test_blocked_incident_pairs(session: Session) -> None:
    a, b, c = (add_report(session) for _ in range(3))
    a_id, b_id, c_id = (group(session, [x.report_id]) for x in (a, b, c))
    block(session, c.report_id, b.report_id)

    pairs = MergeRepository(session).blocked_incident_pairs([a_id, b_id, c_id])

    assert pairs == {frozenset({b_id, c_id})}


def test_candidate_incidents_count_active_members_and_age_by_received_at(
    session: Session,
) -> None:
    old = add_report(session, received_at=T0 - timedelta(hours=3))
    new = add_report(session, received_at=T0)
    incident_id = group(session, [old.report_id, new.report_id])

    [candidate] = MergeRepository(session).candidate_incidents([incident_id]).values()

    assert candidate.incident_id == incident_id
    assert candidate.active_count == 2
    assert candidate.oldest_received_at == T0 - timedelta(hours=3)


def test_reads_never_write(session: Session) -> None:
    member = add_report(session, embedding=BASE)
    incident_id = group(session, [member.report_id])
    me = _new(session)
    repo = MergeRepository(session)

    repo.nearby_members(me, THRESHOLDS)
    repo.nearest_member(me)

    assert session.get(Incident, incident_id) is not None
    assert not session.dirty and not session.new
