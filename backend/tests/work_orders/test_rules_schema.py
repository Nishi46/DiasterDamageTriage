from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.work_orders.rules import (
    DEFAULT_RULES_PATH,
    WorkOrderRulesError,
    load_work_order_rules,
)


def _minimal() -> dict[str, Any]:
    entry = {"crew_type": "crew", "equipment": ["cones"], "safety_notes": []}
    return {
        "crew_types": {"crew": "Crew", "liaison": "Utility liaison"},
        "types": {
            name: dict(entry)
            for name in ("fallen_tree", "flooding", "road_damage", "downed_line", "unclassified")
        },
        "hazard_overrides": {"live_wire": {"crew_type": "liaison", "safety_add": ["Stay back."]}},
        "no_location": {"safety_add": ["Location needs confirming."]},
    }


def _write(tmp_path: Path, data: Any) -> Path:
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


def test_a_minimal_valid_file_loads(tmp_path: Path) -> None:
    rules = load_work_order_rules(_write(tmp_path, _minimal()))

    assert rules.crew_types == {"crew": "Crew", "liaison": "Utility liaison"}
    assert rules.types["unclassified"].crew_type == "crew"


def test_the_packaged_file_loads() -> None:
    rules = load_work_order_rules(DEFAULT_RULES_PATH)

    assert rules.types["downed_line"].crew_type == "utility_liaison"


def _drop_type(data: dict[str, Any]) -> None:
    del data["types"]["flooding"]


def _drop_unclassified(data: dict[str, Any]) -> None:
    del data["types"]["unclassified"]


def _unknown_override(data: dict[str, Any]) -> None:
    data["hazard_overrides"]["water_depth_none"] = {"equipment_add": ["boots"]}


def _unknown_crew_in_type(data: dict[str, Any]) -> None:
    data["types"]["flooding"]["crew_type"] = "boat_crew"


def _unknown_crew_in_override(data: dict[str, Any]) -> None:
    data["hazard_overrides"]["live_wire"]["crew_type"] = "boat_crew"


def _empty_item(data: dict[str, Any]) -> None:
    data["types"]["road_damage"]["equipment"] = [""]


def _long_item(data: dict[str, Any]) -> None:
    data["no_location"]["safety_add"] = ["x" * 121]


def _extra_key(data: dict[str, Any]) -> None:
    data["types"]["fallen_tree"]["notes"] = []


@pytest.mark.parametrize(
    ("mutate", "field"),
    [
        (_drop_type, "flooding"),
        (_drop_unclassified, "unclassified"),
        (_unknown_override, "water_depth_none"),
        (_unknown_crew_in_type, "boat_crew"),
        (_unknown_crew_in_override, "boat_crew"),
        (_empty_item, "types.road_damage.equipment"),
        (_long_item, "no_location.safety_add"),
        (_extra_key, "notes"),
    ],
    ids=lambda v: getattr(v, "__name__", str(v)),
)
def test_a_bad_file_names_the_field(
    tmp_path: Path, mutate: Callable[[dict[str, Any]], None], field: str
) -> None:
    data = _minimal()
    mutate(data)
    path = _write(tmp_path, data)

    with pytest.raises(WorkOrderRulesError) as caught:
        load_work_order_rules(path)

    assert field in str(caught.value)
    assert str(path) in str(caught.value)


def test_not_a_mapping(tmp_path: Path) -> None:
    with pytest.raises(WorkOrderRulesError, match="mapping"):
        load_work_order_rules(_write(tmp_path, ["a", "b"]))


def test_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(WorkOrderRulesError, match="can't read"):
        load_work_order_rules(tmp_path / "nope.yaml")


def test_bad_yaml(tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text("types: [unclosed")

    with pytest.raises(WorkOrderRulesError, match="not valid YAML"):
        load_work_order_rules(path)
