"""`pick_damage_type`: an incident's type from its members' current extractions."""

from datetime import UTC, datetime, timedelta

from app.domain.enums import DamageType
from app.merge.cached import MemberExtraction, pick_damage_type

T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
MIN_CONFIDENCE = 0.4


def m(
    damage_type: str | None, *, minutes: int = 0, confidence: float | None = 0.9
) -> MemberExtraction:
    return MemberExtraction(
        damage_type=damage_type,
        confidence=confidence,
        received_at=T0 + timedelta(minutes=minutes),
    )


def test_majority_wins() -> None:
    members = [m("flooding", minutes=9), m("fallen_tree"), m("fallen_tree", minutes=1)]

    assert pick_damage_type(members, MIN_CONFIDENCE) is DamageType.FALLEN_TREE


def test_a_tie_goes_to_the_most_recent_report() -> None:
    members = [m("fallen_tree", minutes=0), m("flooding", minutes=5)]

    assert pick_damage_type(members, MIN_CONFIDENCE) is DamageType.FLOODING
    assert pick_damage_type(list(reversed(members)), MIN_CONFIDENCE) is DamageType.FLOODING


def test_low_confidence_and_missing_extractions_are_ignored() -> None:
    members = [
        m("flooding"),
        m("fallen_tree", minutes=1, confidence=0.1),
        m("fallen_tree", minutes=2, confidence=0.39),
        m(None, minutes=3, confidence=None),
    ]

    assert pick_damage_type(members, MIN_CONFIDENCE) is DamageType.FLOODING


def test_at_the_threshold_counts() -> None:
    assert (
        pick_damage_type([m("road_damage", confidence=0.4)], MIN_CONFIDENCE)
        is DamageType.ROAD_DAMAGE
    )


def test_all_ignored_is_none() -> None:
    members = [m("fallen_tree", confidence=0.1), m(None, confidence=None)]

    assert pick_damage_type(members, MIN_CONFIDENCE) is None
    assert pick_damage_type([], MIN_CONFIDENCE) is None
