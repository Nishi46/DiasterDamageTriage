import random
import uuid
from typing import Any

from app.domain.enums import DamageType, Severity, WaterDepth
from app.extraction.schema import ExtractionOutput
from app.priority.facts import HAZARD_FLAGS, MemberFacts, build_facts
from tests.factories import default_raw_output

MIN_CONFIDENCE = 0.4
NO_HAZARDS = {
    "road_blocked": False,
    "live_wire": False,
    "structure_hit": False,
    "vehicle_involved": False,
    "water_depth": "none",
}


def member(
    *, confidence: float = 0.9, hazards: dict[str, Any] | None = None, **overrides: Any
) -> MemberFacts:
    raw = default_raw_output(
        confidence=confidence, hazards={**NO_HAZARDS, **(hazards or {})}, **overrides
    )
    return MemberFacts(report_id=uuid.uuid4(), output=ExtractionOutput.model_validate(raw))


def failed() -> MemberFacts:
    return MemberFacts(report_id=uuid.uuid4(), output=None)


def test_hazard_flags_are_the_boolean_hazards() -> None:
    assert set(HAZARD_FLAGS) == {"road_blocked", "live_wire", "structure_hit", "vehicle_involved"}


def test_any_member_hazard_counts() -> None:
    members = [member(hazards={"live_wire": True}), member(), member(), member()]

    facts = build_facts(DamageType.DOWNED_LINE, members, MIN_CONFIDENCE)

    assert facts.report_count == 4
    assert facts.hazard_counts["live_wire"] == 1
    assert facts.hazard_counts["road_blocked"] == 0


def test_severity_is_the_max_over_confident_members() -> None:
    members = [
        member(severity="low"),
        member(severity="medium"),
        member(severity="high", confidence=0.1),
    ]

    facts = build_facts(DamageType.FALLEN_TREE, members, MIN_CONFIDENCE)

    assert facts.max_severity is Severity.MEDIUM


def test_water_depth_is_the_worst_value() -> None:
    members = [
        member(hazards={"water_depth": "shallow"}),
        member(hazards={"water_depth": "deep"}),
        member(),
    ]

    facts = build_facts(DamageType.FLOODING, members, MIN_CONFIDENCE)

    assert facts.worst_water_depth is WaterDepth.DEEP


def test_low_confidence_member_adds_only_count_and_people_in_danger() -> None:
    doubtful = member(
        confidence=0.1,
        severity="high",
        people_in_danger=True,
        hazards={"live_wire": True, "road_blocked": True, "water_depth": "deep"},
    )

    facts = build_facts(None, [doubtful, member(severity="low")], MIN_CONFIDENCE)

    assert facts.report_count == 2
    assert facts.people_in_danger is True
    assert all(count == 0 for count in facts.hazard_counts.values())
    assert facts.worst_water_depth is WaterDepth.NONE
    assert facts.max_severity is Severity.LOW


def test_failed_member_adds_only_to_the_count() -> None:
    facts = build_facts(DamageType.FALLEN_TREE, [failed(), member()], MIN_CONFIDENCE)

    assert facts.report_count == 2
    assert facts.low_confidence is False


def test_low_confidence_threshold_boundary() -> None:
    assert build_facts(None, [member(confidence=0.1)], MIN_CONFIDENCE).low_confidence is True
    exactly = build_facts(None, [member(confidence=MIN_CONFIDENCE)], MIN_CONFIDENCE)
    assert exactly.low_confidence is False
    mixed = [member(confidence=0.1), member(confidence=0.9)]
    assert build_facts(None, mixed, MIN_CONFIDENCE).low_confidence is False
    assert build_facts(None, [failed()], MIN_CONFIDENCE).low_confidence is False
    both = [member(confidence=0.1), failed()]
    assert build_facts(None, both, MIN_CONFIDENCE).low_confidence is True


def test_people_in_danger_from_a_confident_member() -> None:
    facts = build_facts(DamageType.FLOODING, [member(people_in_danger=True)], MIN_CONFIDENCE)

    assert facts.people_in_danger is True


def test_no_members_gives_empty_facts() -> None:
    facts = build_facts(DamageType.FLOODING, [], MIN_CONFIDENCE)

    assert facts.report_count == 0
    assert facts.max_severity is None
    assert facts.low_confidence is False


def test_member_order_irrelevant() -> None:
    members = [
        member(severity="high", hazards={"road_blocked": True}),
        member(confidence=0.2, people_in_danger=True),
        member(hazards={"water_depth": "shallow"}),
        failed(),
    ]
    shuffled = members[:]
    random.Random(7).shuffle(shuffled)

    assert build_facts(DamageType.FALLEN_TREE, members, MIN_CONFIDENCE) == build_facts(
        DamageType.FALLEN_TREE, shuffled, MIN_CONFIDENCE
    )
