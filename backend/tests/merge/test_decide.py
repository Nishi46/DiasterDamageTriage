"""`decide()`: the pure merge decision over hand-built member rows (no database)."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.merge import CandidateIncident, FailedCheck, MemberMatch, MergeThresholds
from app.merge.decide import decide

THRESHOLDS = MergeThresholds(
    max_distance_m=150,
    time_window_h=12,
    min_similarity=0.75,
    min_confidence=0.4,
    allow_incident_merge=True,
    min_radius_m=10,
    max_candidates=200,
)
T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)


def _id(n: int) -> uuid.UUID:
    return uuid.UUID(int=n)


A, B, C = _id(1), _id(2), _id(3)


def member(incident_id: uuid.UUID, **overrides: object) -> MemberMatch:
    fields: dict[str, object] = {
        "incident_id": incident_id,
        "report_id": uuid.uuid4(),
        "distance_m": 40.0,
        "time_gap_s": 600.0,
        "same_type": True,
        "same_model": True,
        "similarity": 0.9,
        "pair_blocked": False,
    }
    fields.update(overrides)
    return MemberMatch(**fields)  # type: ignore[arg-type]


def incident(incident_id: uuid.UUID, *, count: int = 1, age_h: float = 1.0) -> CandidateIncident:
    return CandidateIncident(
        incident_id=incident_id,
        active_count=count,
        oldest_received_at=T0 - timedelta(hours=age_h),
    )


def incidents(*items: CandidateIncident) -> dict[uuid.UUID, CandidateIncident]:
    return {item.incident_id: item for item in items}


def test_one_passing_member_joins_its_incident() -> None:
    m = member(A)

    decision = decide([m], incidents(incident(A)), frozenset(), frozenset(), THRESHOLDS)

    assert decision.winner is not None
    assert decision.winner.incident_id == A
    assert decision.winner.match == m
    assert decision.survivor_id == A
    assert decision.absorbed_ids == ()
    assert decision.runner_up is None
    assert decision.candidate_count == 1
    assert decision.nearest_rejected is None


def test_no_members_at_all_creates_with_nothing_rejected() -> None:
    decision = decide([], {}, frozenset(), frozenset(), THRESHOLDS)

    assert decision.winner is None
    assert decision.survivor_id is None
    assert decision.candidate_count == 0
    assert decision.nearest_rejected is None


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"same_type": False, "distance_m": 400.0}, FailedCheck.DAMAGE_TYPE),
        ({"distance_m": 150.5, "time_gap_s": 99_999.0}, FailedCheck.DISTANCE),
        ({"time_gap_s": 20 * 3600.0, "similarity": 0.1}, FailedCheck.TIME_WINDOW),
        ({"same_model": False, "similarity": None}, FailedCheck.EMBEDDING_MODEL),
        ({"similarity": 0.5, "pair_blocked": True}, FailedCheck.SIMILARITY),
        ({"pair_blocked": True}, FailedCheck.BLOCKED),
    ],
)
def test_each_check_is_named_as_the_first_failure(
    overrides: dict[str, object], expected: FailedCheck
) -> None:
    m = member(A, **overrides)

    decision = decide([m], incidents(incident(A)), frozenset(), frozenset(), THRESHOLDS)

    assert decision.winner is None
    assert decision.nearest_rejected is not None
    assert decision.nearest_rejected.match == m
    assert decision.nearest_rejected.failed_check is expected


def test_boundaries_are_inclusive() -> None:
    m = member(A, distance_m=150.0, time_gap_s=12 * 3600.0, similarity=0.75)

    decision = decide([m], incidents(incident(A)), frozenset(), frozenset(), THRESHOLDS)

    assert decision.winner is not None


def test_nearest_rejected_is_the_closest_failing_member() -> None:
    far = member(A, distance_m=120.0, similarity=0.5)
    near = member(B, distance_m=30.0, same_type=False)

    decision = decide(
        [far, near], incidents(incident(A), incident(B)), frozenset(), frozenset(), THRESHOLDS
    )

    assert decision.nearest_rejected is not None
    assert decision.nearest_rejected.match == near
    assert decision.nearest_rejected.failed_check is FailedCheck.DAMAGE_TYPE


def test_a_member_of_another_model_never_passes() -> None:
    m = member(A, same_model=False, similarity=None)

    decision = decide([m], incidents(incident(A)), frozenset(), frozenset(), THRESHOLDS)

    assert decision.winner is None


def test_distance_is_to_nearest_member_not_centroid() -> None:
    # A long flooded street: one member is 140 m away, the others are far beyond.
    members = [
        member(A, distance_m=140.0),
        member(A, distance_m=260.0),
        member(A, distance_m=380.0),
    ]

    decision = decide(
        members, incidents(incident(A, count=3)), frozenset(), frozenset(), THRESHOLDS
    )

    assert decision.winner is not None
    assert decision.winner.match == members[0]


def test_matched_member_is_the_most_similar_passing_one() -> None:
    low = member(A, similarity=0.8, distance_m=10.0)
    high = member(A, similarity=0.95, distance_m=100.0)
    failing = member(A, similarity=0.99, distance_m=500.0)

    decision = decide(
        [low, high, failing], incidents(incident(A, count=3)), frozenset(), frozenset(), THRESHOLDS
    )

    assert decision.winner is not None
    assert decision.winner.match == high


def test_whole_incident_block_excludes_it_even_when_another_member_passes() -> None:
    passing = member(A)

    decision = decide(
        [passing], incidents(incident(A, count=2)), frozenset({A}), frozenset(), THRESHOLDS
    )

    assert decision.winner is None
    assert decision.nearest_rejected is not None
    assert decision.nearest_rejected.failed_check is FailedCheck.BLOCKED


def test_ranking_by_similarity_first() -> None:
    a = member(A, similarity=0.8, distance_m=10.0)
    b = member(B, similarity=0.9, distance_m=100.0)

    decision = decide(
        [a, b],
        incidents(incident(A), incident(B)),
        frozenset(),
        frozenset({frozenset({A, B})}),
        THRESHOLDS,
    )

    assert decision.winner is not None
    assert decision.winner.incident_id == B
    assert decision.runner_up is not None
    assert decision.runner_up.incident_id == A
    assert decision.candidate_count == 2


def test_similarity_tie_goes_to_the_shorter_distance() -> None:
    a = member(A, similarity=0.9, distance_m=100.0)
    b = member(B, similarity=0.9, distance_m=20.0)

    decision = decide(
        [a, b],
        incidents(incident(A), incident(B)),
        frozenset(),
        frozenset({frozenset({A, B})}),
        THRESHOLDS,
    )

    assert decision.winner is not None
    assert decision.winner.incident_id == B


def test_similarity_and_distance_tie_goes_to_the_oldest_incident() -> None:
    a = member(A, similarity=0.9, distance_m=20.0)
    b = member(B, similarity=0.9, distance_m=20.0)

    decision = decide(
        [a, b],
        incidents(incident(A, age_h=1), incident(B, age_h=5)),
        frozenset(),
        frozenset({frozenset({A, B})}),
        THRESHOLDS,
    )

    assert decision.winner is not None
    assert decision.winner.incident_id == B


def test_survivor_is_the_bigger_incident_even_when_it_is_not_the_winner() -> None:
    a = member(A, similarity=0.8)
    b = member(B, similarity=0.95)

    decision = decide(
        [a, b],
        incidents(incident(A, count=2), incident(B, count=1)),
        frozenset(),
        frozenset(),
        THRESHOLDS,
    )

    assert decision.winner is not None
    assert decision.winner.incident_id == B
    assert decision.survivor_id == A
    assert decision.absorbed_ids == (B,)


def test_survivor_tie_goes_to_the_oldest() -> None:
    a = member(A, similarity=0.95)
    b = member(B, similarity=0.8)

    decision = decide(
        [a, b],
        incidents(incident(A, count=2, age_h=1), incident(B, count=2, age_h=3)),
        frozenset(),
        frozenset(),
        THRESHOLDS,
    )

    assert decision.survivor_id == B
    assert decision.absorbed_ids == (A,)


def test_a_cross_block_keeps_that_candidate_out_of_the_absorb_list() -> None:
    a = member(A, similarity=0.95)
    b = member(B, similarity=0.8)

    decision = decide(
        [a, b],
        incidents(incident(A), incident(B, count=5)),
        frozenset(),
        frozenset({frozenset({A, B})}),
        THRESHOLDS,
    )

    assert decision.winner is not None
    assert decision.winner.incident_id == A
    assert decision.survivor_id == A
    assert decision.absorbed_ids == ()


def test_blocks_are_checked_against_the_growing_merged_set() -> None:
    # A-B allowed, A-C allowed, B-C blocked: only the first of B and C by rank comes in.
    a = member(A, similarity=0.95)
    b = member(B, similarity=0.9)
    c = member(C, similarity=0.85)

    decision = decide(
        [a, b, c],
        incidents(incident(A, count=3), incident(B), incident(C)),
        frozenset(),
        frozenset({frozenset({B, C})}),
        THRESHOLDS,
    )

    assert decision.survivor_id == A
    assert decision.absorbed_ids == (B,)


def test_incident_merge_off_joins_only_the_winner() -> None:
    a = member(A, similarity=0.8)
    b = member(B, similarity=0.95)

    decision = decide(
        [a, b],
        incidents(incident(A, count=4), incident(B)),
        frozenset(),
        frozenset(),
        replace(THRESHOLDS, allow_incident_merge=False),
    )

    assert decision.winner is not None
    assert decision.survivor_id == B
    assert decision.absorbed_ids == ()
    assert decision.candidate_count == 2
