"""The extraction contract (shared contracts, "Extraction output").

`raw_output` on a succeeded `report_extractions` row is exactly
`ExtractionOutput.model_dump(mode="json")` (R12).
"""

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.domain.enums import DamageType, Severity, WaterDepth

# The hint is copied from the resident's text; anything longer is not a hint.
LOCATION_HINT_MAX_LENGTH = 200

SUMMARY_MAX_LENGTH = 500

# Keywords Pydantic emits that Gemini's response_schema (an OpenAPI subset) rejects.
_DROPPED_KEYWORDS = frozenset({"title", "additionalProperties", "default"})


class Hazards(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    road_blocked: bool
    live_wire: bool
    structure_hit: bool
    vehicle_involved: bool
    water_depth: Annotated[WaterDepth, Field(strict=False)]


class ExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    # Enums arrive as JSON strings, so they alone are validated in lax mode.
    damage_type: Annotated[DamageType, Field(strict=False)]
    severity: Annotated[Severity, Field(strict=False)]
    hazards: Hazards
    summary: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=SUMMARY_MAX_LENGTH)
    ]
    location_hint: str | None = Field(default=None, max_length=LOCATION_HINT_MAX_LENGTH)
    people_in_danger: bool
    # Lax so a JSON integer such as 1 is accepted as 1.0.
    confidence: Annotated[float, Field(ge=0, le=1, strict=False)]


def provider_json_schema() -> dict[str, Any]:
    """`ExtractionOutput`'s JSON schema in the subset both Gemini and Ollama accept:
    references inlined, `X | None` written as `nullable`, Pydantic-only keywords removed."""
    schema = ExtractionOutput.model_json_schema()
    definitions: dict[str, Any] = schema.pop("$defs", {})
    converted: dict[str, Any] = _convert(schema, definitions)
    return converted


def _convert(node: Any, definitions: dict[str, Any]) -> Any:
    if isinstance(node, list):
        return [_convert(item, definitions) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        name = node["$ref"].rsplit("/", 1)[-1]
        return _convert(definitions[name], definitions)
    if "anyOf" in node:
        options = [option for option in node["anyOf"] if option != {"type": "null"}]
        if len(options) != 1 or len(options) == len(node["anyOf"]):
            raise ValueError(f"Only `X | None` unions are supported, got {node['anyOf']}")
        rest = {k: v for k, v in node.items() if k != "anyOf"}
        return {
            **_convert(options[0], definitions),
            **_convert(rest, definitions),
            "nullable": True,
        }
    return {
        key: _convert(value, definitions)
        if key != "properties"
        else {name: _convert(prop, definitions) for name, prop in value.items()}
        for key, value in node.items()
        if key not in _DROPPED_KEYWORDS
    }
