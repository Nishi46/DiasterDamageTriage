import uuid
from typing import Any

import pytest

from app.domain.enums import DamageType, IncidentStatus, LocationSource, WaterDepth
from app.domain.incidents import LatLon
from app.domain.work_orders import IncidentSnapshot, StructuredFields
from app.extraction.schema import ExtractionOutput
from app.priority.facts import MemberFacts
from app.work_orders.build import build_structured, template_description
from app.work_orders.rules import DEFAULT_RULES_PATH, WorkOrderRules, load_work_order_rules
from tests.factories import default_raw_output

MIN_CONFIDENCE = 0.4
MAPLE = "near the school on Maple"


@pytest.fixture(scope="module")
def rules() -> WorkOrderRules:
    return load_work_order_rules(DEFAULT_RULES_PATH)


def _snapshot(**overrides: Any) -> IncidentSnapshot:
    fields: dict[str, Any] = {
        "id": uuid.uuid4(),
        "status": IncidentStatus.OPEN,
        "version": 3,
        "merged_into_id": None,
        "report_count": 3,
        "damage_type": DamageType.FALLEN_TREE,
        "priority": 82,
        "priority_reasons": ({"code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 25},),
        "location": LatLon(lat=37.66, lon=-121.87),
        "radius_m": 35.0,
        "location_source": LocationSource.GPS,
    }
    fields.update(overrides)
    return IncidentSnapshot(**fields)


def _member(**overrides: Any) -> MemberFacts:
    hazards = {
        "road_blocked": False,
        "live_wire": False,
        "structure_hit": False,
        "vehicle_involved": False,
        "water_depth": "none",
    }
    hazards.update(overrides.pop("hazards", {}))
    output = default_raw_output(hazards=hazards, **overrides)
    return MemberFacts(report_id=uuid.uuid4(), output=ExtractionOutput.model_validate(output))


def _failed() -> MemberFacts:
    return MemberFacts(report_id=uuid.uuid4(), output=None)


def _build(rules: WorkOrderRules, members: list[MemberFacts], **snapshot: Any) -> StructuredFields:
    return build_structured(
        _snapshot(report_count=len(members), **snapshot), members, rules, MIN_CONFIDENCE
    )


def test_hazards_combine_across_confident_members(rules: WorkOrderRules) -> None:
    members = [
        _member(hazards={"road_blocked": True}, location_hint=MAPLE),
        _member(hazards={"water_depth": "shallow"}, location_hint=MAPLE),
        _member(hazards={"water_depth": "deep"}),
    ]

    fields = _build(rules, members)

    assert fields.hazards.road_blocked is True
    assert fields.hazards.water_depth is WaterDepth.DEEP
    assert fields.hazards.live_wire is False


def test_a_low_confidence_members_hazards_are_ignored(rules: WorkOrderRules) -> None:
    members = [_member(), _member(hazards={"live_wire": True}, confidence=0.1, summary="a deer")]

    fields = _build(rules, members)

    assert fields.hazards.live_wire is False
    assert "a deer" not in fields.summaries
    assert fields.crew_type == "tree_crew"


def test_a_failed_member_counts_in_the_report_count_only(rules: WorkOrderRules) -> None:
    members = [_member(location_hint=MAPLE), _member(location_hint=MAPLE), _failed()]

    fields = _build(rules, members)

    assert fields.report_count == 3
    assert fields.title == f"Fallen tree — {MAPLE} (3 reports)"
    assert len(fields.summaries) == 2


def test_one_report_reads_singular(rules: WorkOrderRules) -> None:
    fields = _build(rules, [_member(location_hint="Main St")])

    assert fields.title == "Fallen tree — Main St (1 report)"


def test_a_long_hint_fits_the_title_and_note_limits(rules: WorkOrderRules) -> None:
    hint = "x" * 200
    fields = _build(rules, [_member(location_hint=hint)])

    assert len(fields.title) <= 120
    assert fields.title.endswith("(1 report)")
    assert fields.location_note == hint


def test_the_note_is_cut_to_300(rules: WorkOrderRules) -> None:
    from app.work_orders.build import pick_location_note

    note = pick_location_note(["y" * 400])

    assert note is not None
    assert len(note) == 300


def test_the_most_common_hint_wins_and_a_tie_goes_to_the_earliest(
    rules: WorkOrderRules,
) -> None:
    common = _build(
        rules,
        [_member(location_hint="A"), _member(location_hint="B"), _member(location_hint="B")],
    )
    tie = _build(rules, [_member(location_hint="A"), _member(location_hint="B")])

    assert common.location_note == "B"
    assert tie.location_note == "A"


def test_blank_hints_are_skipped(rules: WorkOrderRules) -> None:
    fields = _build(rules, [_member(location_hint="  "), _member(location_hint=None)])

    assert fields.location_note is None
    assert "location to confirm" in fields.title


def test_unclassified_type_label(rules: WorkOrderRules) -> None:
    fields = _build(rules, [_member(location_hint="Main St")], damage_type=None)

    assert fields.title.startswith("Unclassified damage — ")
    assert fields.crew_type == "assessment_crew"


def test_location_comes_from_the_incident(rules: WorkOrderRules) -> None:
    fields = _build(rules, [_member()], location=None, radius_m=None)

    assert fields.location is None
    assert fields.radius_m is None
    assert fields.safety_notes[-1].startswith("Location needs confirming")


def test_the_template_fills_every_slot(rules: WorkOrderRules) -> None:
    fields = _build(
        rules,
        [
            _member(hazards={"road_blocked": True}, location_hint=MAPLE),
            _member(hazards={"live_wire": True}, location_hint=MAPLE),
        ],
    )

    text = template_description(fields)

    assert text.startswith(f"Fallen tree reported at {MAPLE} (2 reports, priority 82).")
    assert "Hazards: road blocked and live wire." in text
    assert "Bring: chainsaw, chipper, cones and detour signs." in text
    assert fields.safety_notes[0] in text


def test_the_template_without_priority_hazards_or_location(rules: WorkOrderRules) -> None:
    fields = _build(rules, [_member()], priority=None)

    text = template_description(fields)

    assert "reported at the marked location (1 report, priority not ranked yet)." in text
    assert "No hazards were reported." in text


def test_template_text_stays_within_the_description_limit(rules: WorkOrderRules) -> None:
    fields = _build(rules, [_member(location_hint="z" * 200)])

    assert len(template_description(fields)) <= 2000
