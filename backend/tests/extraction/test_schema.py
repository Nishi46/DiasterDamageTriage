import copy
from typing import Any

import pytest
from pydantic import ValidationError

from app.domain.enums import DamageType, Severity, WaterDepth
from app.extraction.schema import ExtractionOutput, provider_json_schema

CONTRACT_EXAMPLE: dict[str, Any] = {
    "damage_type": "fallen_tree",
    "severity": "high",
    "hazards": {
        "road_blocked": True,
        "live_wire": False,
        "structure_hit": False,
        "vehicle_involved": False,
        "water_depth": "none",
    },
    "summary": "Large oak across both lanes of Maple St near the school.",
    "location_hint": "near the school on Maple",
    "people_in_danger": False,
    "confidence": 0.86,
}


def _with(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(CONTRACT_EXAMPLE)
    data.update(changes)
    return data


def _with_hazard(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(CONTRACT_EXAMPLE)
    data["hazards"].update(changes)
    return data


def test_contract_example_validates() -> None:
    output = ExtractionOutput.model_validate(CONTRACT_EXAMPLE)

    assert output.damage_type is DamageType.FALLEN_TREE
    assert output.severity is Severity.HIGH
    assert output.hazards.water_depth is WaterDepth.NONE
    assert output.model_dump(mode="json") == CONTRACT_EXAMPLE


def test_validates_from_json_text() -> None:
    output = ExtractionOutput.model_validate_json(
        ExtractionOutput.model_validate(CONTRACT_EXAMPLE).model_dump_json()
    )

    assert output.confidence == 0.86


def test_low_confidence_is_valid() -> None:
    assert ExtractionOutput.model_validate(_with(confidence=0.05)).confidence == 0.05


def test_location_hint_is_optional() -> None:
    data = _with()
    del data["location_hint"]

    assert ExtractionOutput.model_validate(data).location_hint is None
    assert ExtractionOutput.model_validate(_with(location_hint=None)).location_hint is None


def test_house_fire_type_rejected() -> None:
    with pytest.raises(ValidationError, match="damage_type"):
        ExtractionOutput.model_validate(_with(damage_type="house_fire"))


@pytest.mark.parametrize("confidence", [-0.1, 1.2])
def test_confidence_outside_zero_to_one_rejected(confidence: float) -> None:
    with pytest.raises(ValidationError, match="confidence"):
        ExtractionOutput.model_validate(_with(confidence=confidence))


def test_unknown_water_depth_rejected() -> None:
    with pytest.raises(ValidationError, match="water_depth"):
        ExtractionOutput.model_validate(_with_hazard(water_depth="knee"))


def test_unknown_extra_key_rejected() -> None:
    with pytest.raises(ValidationError, match="priority"):
        ExtractionOutput.model_validate(_with(priority=99))


def test_unknown_hazard_key_rejected() -> None:
    with pytest.raises(ValidationError, match="gas_leak"):
        ExtractionOutput.model_validate(_with_hazard(gas_leak=True))


def test_missing_hazard_rejected() -> None:
    data = _with()
    del data["hazards"]["live_wire"]

    with pytest.raises(ValidationError, match="live_wire"):
        ExtractionOutput.model_validate(data)


@pytest.mark.parametrize("summary", ["", "   ", "x" * 501])
def test_bad_summary_rejected(summary: str) -> None:
    with pytest.raises(ValidationError, match="summary"):
        ExtractionOutput.model_validate(_with(summary=summary))


def test_booleans_are_not_coerced_from_strings() -> None:
    with pytest.raises(ValidationError, match="people_in_danger"):
        ExtractionOutput.model_validate(_with(people_in_danger="yes"))


def _walk(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        found.append(node)
        for value in node.values():
            found.extend(_walk(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_walk(value))
    return found


def test_provider_schema_has_no_keywords_gemini_rejects() -> None:
    schema = provider_json_schema()
    banned = {"$ref", "$defs", "additionalProperties", "title", "default", "anyOf", "const"}

    for node in _walk(schema):
        assert banned.isdisjoint(node), node


def test_provider_schema_shape() -> None:
    schema = provider_json_schema()

    assert schema["type"] == "object"
    assert set(schema["required"]) == set(CONTRACT_EXAMPLE) - {"location_hint"}
    assert schema["properties"]["damage_type"]["enum"] == [t.value for t in DamageType]
    assert schema["properties"]["severity"]["enum"] == [s.value for s in Severity]
    hazards = schema["properties"]["hazards"]
    assert hazards["type"] == "object"
    assert hazards["properties"]["water_depth"]["enum"] == [d.value for d in WaterDepth]
    assert set(hazards["required"]) == set(CONTRACT_EXAMPLE["hazards"])
    assert schema["properties"]["location_hint"] == {
        "type": "string",
        "maxLength": 200,
        "nullable": True,
    }
    assert schema["properties"]["confidence"]["minimum"] == 0
    assert schema["properties"]["confidence"]["maximum"] == 1


def test_a_location_hint_over_200_characters_is_rejected() -> None:
    ExtractionOutput.model_validate(_with(location_hint="x" * 200))
    with pytest.raises(ValidationError):
        ExtractionOutput.model_validate(_with(location_hint="x" * 201))
