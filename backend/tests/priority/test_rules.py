from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.domain.enums import DamageType, Severity
from app.priority.rules import (
    DEFAULT_RULES_PATH,
    MAX_LABEL_LENGTH,
    PriorityRulesError,
    load_rules,
)


def _shipped() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(DEFAULT_RULES_PATH.read_text())
    return data


def _write(tmp_path: Path, data: Any) -> Path:
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


def test_the_shipped_file_loads_with_the_v1_weights() -> None:
    rules = load_rules(DEFAULT_RULES_PATH)

    assert rules.version == "v1"
    assert rules.max_score == 100
    assert rules.base_points(DamageType.DOWNED_LINE) == 25
    assert rules.base_points(DamageType.FALLEN_TREE) == 10
    assert rules.hazards["live_wire"].code == "LIVE_WIRE"
    assert rules.hazards["live_wire"].points == 40
    assert rules.hazards["road_blocked"].points == 25
    assert rules.water_depth["deep"].points == 20
    assert rules.severity_rule(Severity.HIGH).points == 15
    assert rules.severity_rule(Severity.LOW).points == 0
    assert rules.corroboration.points_per_extra_report == 3
    assert rules.corroboration.max_points == 12
    assert rules.unclassified.code == "NEEDS_REVIEW"
    assert rules.unclassified.points == 20
    assert rules.informational.people_in_danger.code == "PEOPLE_IN_DANGER"
    assert rules.informational.single_report.code == "SINGLE_REPORT"
    assert rules.informational.single_report.label == "Based on 1 report"
    assert "SINGLE_REPORT" in rules.informational_codes
    assert rules.near_sensitive_site.enabled is False


def _set(*keys: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def mutate(data: dict[str, Any]) -> None:
        node = data
        for key in keys[:-1]:
            node = node[key]
        node[keys[-1]] = value

    return mutate


def _delete(*keys: str) -> Callable[[dict[str, Any]], None]:
    def mutate(data: dict[str, Any]) -> None:
        node = data
        for key in keys[:-1]:
            node = node[key]
        del node[keys[-1]]

    return mutate


BAD_EDITS: list[tuple[str, Callable[[dict[str, Any]], None], str]] = [
    ("unknown top-level key", _set("colour", value="red"), "colour"),
    (
        "unknown hazard",
        _set("hazards", "sinkhole", value={"code": "SINKHOLE", "label": "Sinkhole", "points": 5}),
        "hazards",
    ),
    ("missing hazard", _delete("hazards", "vehicle_involved"), "hazards"),
    ("negative points", _set("hazards", "live_wire", "points", value=-5), "hazards.live_wire"),
    ("points above max", _set("hazards", "live_wire", "points", value=101), "hazards.live_wire"),
    ("string points", _set("severity", "high", "points", value="15"), "severity.high.points"),
    ("base_by_type missing flooding", _delete("base_by_type", "flooding"), "base_by_type"),
    ("severity missing low", _delete("severity", "low"), "severity"),
    (
        "water depth none",
        _set("water_depth", "none", value={"code": "DRY", "label": "Dry", "points": 0}),
        "water_depth",
    ),
    ("duplicate code", _set("hazards", "road_blocked", "code", value="LIVE_WIRE"), "LIVE_WIRE"),
    (
        "code clashes with a type code",
        _set("unclassified", "code", value="TYPE_FLOODING"),
        "TYPE_FLOODING",
    ),
    (
        "lower-case code",
        _set("hazards", "live_wire", "code", value="live_wire"),
        "hazards.live_wire.code",
    ),
    (
        "template without {n}",
        _set("corroboration", "label_template", value="many reports"),
        "corroboration.label_template",
    ),
    (
        "template with another field",
        _set("corroboration", "label_template", value="{n} of {m}"),
        "corroboration.label_template",
    ),
    (
        "template reaching an attribute",
        _set("corroboration", "label_template", value="{n} reports {n.__class__.__mro__}"),
        "corroboration.label_template",
    ),
    (
        "template indexing the field",
        _set("corroboration", "label_template", value="{n} reports {n[0]}"),
        "corroboration.label_template",
    ),
    (
        "template with a format spec",
        _set("corroboration", "label_template", value="{n} reports {n:>1000}"),
        "corroboration.label_template",
    ),
    (
        "template with a conversion",
        _set("corroboration", "label_template", value="{n} reports {n!r}"),
        "corroboration.label_template",
    ),
    (
        "template with a positional field",
        _set("corroboration", "label_template", value="{n} reports {}"),
        "corroboration.label_template",
    ),
    (
        "template whose {n} is an escaped literal",
        _set("corroboration", "label_template", value="{{n}} reports"),
        "corroboration.label_template",
    ),
    (
        "near label reaching an attribute",
        _set("near_sensitive_site", "label", value="Near {place} {place.__doc__}"),
        "near_sensitive_site.label",
    ),
    (
        "label too long",
        _set("hazards", "live_wire", "label", value="x" * (MAX_LABEL_LENGTH + 1)),
        "hazards.live_wire.label",
    ),
    (
        "template too long",
        _set("corroboration", "label_template", value="{n}" + "x" * MAX_LABEL_LENGTH),
        "corroboration.label_template",
    ),
    (
        "near label without {place}",
        _set("near_sensitive_site", "label", value="Nearby"),
        "near_sensitive_site.label",
    ),
    (
        "near_sensitive_site enabled",
        _set("near_sensitive_site", "enabled", value=True),
        "near_sensitive_site.enabled",
    ),
    ("max_score 150", _set("max_score", value=150), "max_score"),
    ("max_score 0", _set("max_score", value=0), "max_score"),
    ("empty version", _set("version", value=""), "version"),
    ("missing informational", _delete("informational"), "informational"),
    (
        "missing single_report",
        _delete("informational", "single_report"),
        "informational.single_report",
    ),
    (
        "single_report reusing another code",
        _set("informational", "single_report", "code", value="LOW_CONFIDENCE"),
        "LOW_CONFIDENCE",
    ),
]


@pytest.mark.parametrize(
    ("edit", "field"), [(e, f) for _, e, f in BAD_EDITS], ids=[name for name, _, _ in BAD_EDITS]
)
def test_invalid_rules_name_the_field(
    tmp_path: Path, edit: Callable[[dict[str, Any]], None], field: str
) -> None:
    data = _shipped()
    edit(data)
    path = _write(tmp_path, data)

    with pytest.raises(PriorityRulesError) as caught:
        load_rules(path)

    message = str(caught.value)
    assert message.startswith(f"{path}: ")
    assert field in message


def test_yaml_that_does_not_parse(tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text("version: [v1\n")

    with pytest.raises(PriorityRulesError, match="not valid YAML"):
        load_rules(path)


def test_a_missing_file(tmp_path: Path) -> None:
    path = tmp_path / "nope.yaml"

    with pytest.raises(PriorityRulesError, match=str(path)):
        load_rules(path)


@pytest.mark.parametrize("content", ["", "   \n", "- a list\n"])
def test_an_empty_or_non_mapping_file(tmp_path: Path, content: str) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(content)

    with pytest.raises(PriorityRulesError, match="mapping"):
        load_rules(path)


def test_a_valid_edited_file_loads(tmp_path: Path) -> None:
    data = _shipped()
    data["version"] = "v2"
    data["hazards"]["live_wire"]["points"] = 10

    rules = load_rules(_write(tmp_path, data))

    assert rules.version == "v2"
    assert rules.hazards["live_wire"].points == 10


def test_a_template_may_repeat_its_field_and_escape_braces(tmp_path: Path) -> None:
    data = _shipped()
    data["corroboration"]["label_template"] = "{n} reports {{so far}}, {n} in all"

    rules = load_rules(_write(tmp_path, data))

    assert rules.corroboration.label_template.format(n=3) == "3 reports {so far}, 3 in all"
