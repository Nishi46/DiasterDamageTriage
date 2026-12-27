"""`crew_plan` over the packaged rules file (spec D8 values)."""

from typing import Any

import pytest

from app.domain.enums import DamageType, WaterDepth
from app.extraction.schema import Hazards
from app.work_orders.rules import (
    DEFAULT_RULES_PATH,
    WorkOrderRules,
    crew_plan,
    load_work_order_rules,
)

LIVE_LINE = "Treat line as live — keep everyone 10 m back."
TRAFFIC = "Set up traffic control before work starts."
CONFIRM = "Location needs confirming"


@pytest.fixture(scope="module")
def rules() -> WorkOrderRules:
    return load_work_order_rules(DEFAULT_RULES_PATH)


def _hazards(**flags: Any) -> Hazards:
    values: dict[str, Any] = {
        "road_blocked": False,
        "live_wire": False,
        "structure_hit": False,
        "vehicle_involved": False,
        "water_depth": WaterDepth.NONE,
    }
    values.update(flags)
    return Hazards(**values)


@pytest.mark.parametrize(
    ("damage_type", "crew", "equipment", "notes"),
    [
        (
            DamageType.FALLEN_TREE,
            "tree_crew",
            ["chainsaw", "chipper", "cones"],
            ["Check for wires tangled in branches before cutting."],
        ),
        (
            DamageType.FLOODING,
            "flood_response",
            ["barricades", "pump", "road closed signs"],
            ["Do not drive through standing water."],
        ),
        (DamageType.ROAD_DAMAGE, "road_crew", ["cones", "cold patch", "warning signs"], []),
        (
            DamageType.DOWNED_LINE,
            "utility_liaison",
            ["cones", "caution tape"],
            [LIVE_LINE, "Notify the utility; city crews do not touch lines."],
        ),
    ],
)
def test_each_type_alone(
    rules: WorkOrderRules,
    damage_type: DamageType,
    crew: str,
    equipment: list[str],
    notes: list[str],
) -> None:
    plan = crew_plan(rules, damage_type, _hazards(), has_location=True)

    assert plan.crew_type == crew
    assert list(plan.equipment) == equipment
    assert list(plan.safety_notes) == notes


def test_road_blocked_adds_detour_signs_and_traffic_control(rules: WorkOrderRules) -> None:
    plan = crew_plan(rules, DamageType.ROAD_DAMAGE, _hazards(road_blocked=True), has_location=True)

    assert plan.crew_type == "road_crew"
    assert plan.equipment[-1] == "detour signs"
    assert plan.safety_notes == (TRAFFIC,)


def test_live_wire_alone_switches_to_the_utility(rules: WorkOrderRules) -> None:
    plan = crew_plan(rules, DamageType.FLOODING, _hazards(live_wire=True), has_location=True)

    assert plan.crew_type == "utility_liaison"
    assert LIVE_LINE in plan.safety_notes


def test_deep_water_adds_a_pump_once(rules: WorkOrderRules) -> None:
    plan = crew_plan(
        rules, DamageType.FLOODING, _hazards(water_depth=WaterDepth.DEEP), has_location=True
    )

    assert plan.equipment.count("pump") == 1
    assert "Water may hide damaged road surface." in plan.safety_notes


def test_downed_line_with_road_blocked(rules: WorkOrderRules) -> None:
    """Edge 11."""
    plan = crew_plan(rules, DamageType.DOWNED_LINE, _hazards(road_blocked=True), has_location=True)

    assert plan.crew_type == "utility_liaison"
    assert LIVE_LINE in plan.safety_notes
    assert TRAFFIC in plan.safety_notes
    assert len(plan.safety_notes) == len(set(plan.safety_notes))
    assert len(plan.equipment) == len(set(plan.equipment))


def test_fallen_tree_with_live_wire_lists_the_live_line_note_once(rules: WorkOrderRules) -> None:
    plan = crew_plan(
        rules,
        DamageType.FALLEN_TREE,
        _hazards(live_wire=True, road_blocked=True),
        has_location=True,
    )

    assert plan.crew_type == "utility_liaison"
    assert plan.safety_notes.count(LIVE_LINE) == 1


def test_no_location_adds_confirm_note(rules: WorkOrderRules) -> None:
    """Edge 10."""
    plan = crew_plan(rules, DamageType.FALLEN_TREE, _hazards(), has_location=False)

    assert any(note.startswith(CONFIRM) for note in plan.safety_notes)
    assert plan.safety_notes[-1].startswith(CONFIRM)


def test_unclassified_gets_an_assessment_crew(rules: WorkOrderRules) -> None:
    plan = crew_plan(rules, None, _hazards(), has_location=True)

    assert plan.crew_type == "assessment_crew"
    assert plan.safety_notes == ("Damage type not confirmed — assess before starting work.",)


def test_overrides_apply_in_file_order(rules: WorkOrderRules) -> None:
    """road_blocked is listed before live_wire and water_depth_deep, so its additions come first."""
    plan = crew_plan(
        rules,
        DamageType.ROAD_DAMAGE,
        _hazards(road_blocked=True, live_wire=True, water_depth=WaterDepth.DEEP),
        has_location=True,
    )

    notes = list(plan.safety_notes)
    assert notes.index(TRAFFIC) < notes.index(LIVE_LINE)
    assert notes.index(LIVE_LINE) < notes.index("Water may hide damaged road surface.")
    assert list(plan.equipment)[-2:] == ["detour signs", "pump"]


def test_crew_options_come_from_the_file_in_order(rules: WorkOrderRules) -> None:
    values = [option.value for option in rules.crew_options()]

    assert values[:4] == ["tree_crew", "flood_response", "road_crew", "utility_liaison"]
    assert "assessment_crew" in values
