"""The work order crew rules file: schema, loading and `crew_plan`.

`rules.yaml` is checked once by `create_app`. Any problem raises `WorkOrderRulesError`
naming the file and the field, so a bad edit stops the api from starting. The rules are
data that tests cover, never something a model writes.
"""

from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Final, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from app.domain.enums import DamageType, WaterDepth
from app.domain.work_orders import LIST_ITEM_MAX_LENGTH, LIST_MAX_ITEMS, CrewOption, CrewPlan
from app.extraction.schema import Hazards
from app.priority.facts import HAZARD_FLAGS

DEFAULT_RULES_PATH: Final = Path(__file__).resolve().parent / "rules.yaml"

# The entry for an incident with no trusted damage type (D9).
UNCLASSIFIED: Final = "unclassified"
WATER_DEPTH_PREFIX: Final = "water_depth_"
TYPE_KEYS: Final = frozenset({*(t.value for t in DamageType), UNCLASSIFIED})
OVERRIDE_KEYS: Final = frozenset(
    {
        *HAZARD_FLAGS,
        *(f"{WATER_DEPTH_PREFIX}{d.value}" for d in WaterDepth if d is not WaterDepth.NONE),
    }
)

Item = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=LIST_ITEM_MAX_LENGTH)
]
Items = Annotated[list[Item], Field(max_length=LIST_MAX_ITEMS)]
CrewValue = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]


class WorkOrderRulesError(ValueError):
    """The rules file is missing or invalid. The message names the file and the field."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TypeEntry(_Strict):
    crew_type: CrewValue
    equipment: Items = []
    safety_notes: Items = []


class Override(_Strict):
    crew_type: CrewValue | None = None
    equipment_add: Items = []
    safety_add: Items = []


class NoLocation(_Strict):
    safety_add: Items = []


class WorkOrderRules(_Strict):
    crew_types: dict[CrewValue, Item]
    types: dict[str, TypeEntry]
    hazard_overrides: dict[str, Override] = {}
    no_location: NoLocation = NoLocation()

    @field_validator("types")
    @classmethod
    def _every_type(cls, value: dict[str, TypeEntry]) -> dict[str, TypeEntry]:
        missing = sorted(TYPE_KEYS - value.keys())
        unknown = sorted(value.keys() - TYPE_KEYS)
        problems = [f"missing {', '.join(missing)}"] if missing else []
        problems += [f"unknown {', '.join(unknown)}"] if unknown else []
        if problems:
            raise ValueError(
                f"keys must be exactly {', '.join(sorted(TYPE_KEYS))}: {'; '.join(problems)}"
            )
        return value

    @field_validator("hazard_overrides")
    @classmethod
    def _known_overrides(cls, value: dict[str, Override]) -> dict[str, Override]:
        unknown = sorted(value.keys() - OVERRIDE_KEYS)
        if unknown:
            raise ValueError(
                f"unknown {', '.join(unknown)}; allowed: {', '.join(sorted(OVERRIDE_KEYS))}"
            )
        return value

    @model_validator(mode="after")
    def _crews_are_listed(self) -> Self:
        used = [(f"types.{k}.crew_type", e.crew_type) for k, e in self.types.items()]
        used += [
            (f"hazard_overrides.{k}.crew_type", o.crew_type)
            for k, o in self.hazard_overrides.items()
            if o.crew_type is not None
        ]
        for field, crew in used:
            if crew not in self.crew_types:
                raise ValueError(f"{field}: {crew} is not listed in crew_types")
        return self

    def crew_options(self) -> tuple[CrewOption, ...]:
        return tuple(CrewOption(value=v, label=label) for v, label in self.crew_types.items())

    def has_crew(self, value: str) -> bool:
        return value in self.crew_types


def _unique(items: Iterable[str]) -> tuple[str, ...]:
    """First occurrence wins; capped at the list limit."""
    return tuple(dict.fromkeys(items))[:LIST_MAX_ITEMS]


def crew_plan(
    rules: WorkOrderRules,
    damage_type: DamageType | None,
    hazards: Hazards,
    *,
    has_location: bool,
) -> CrewPlan:
    """The type's entry (or `unclassified`), then each matching override in file order,
    then `no_location`. The last crew override wins; repeated items are dropped."""
    entry = rules.types[UNCLASSIFIED if damage_type is None else damage_type.value]
    crew = entry.crew_type
    equipment = list(entry.equipment)
    notes = list(entry.safety_notes)
    depth_key = f"{WATER_DEPTH_PREFIX}{hazards.water_depth.value}"
    for key, override in rules.hazard_overrides.items():
        applies = key == depth_key or (key in HAZARD_FLAGS and bool(getattr(hazards, key)))
        if not applies:
            continue
        if override.crew_type is not None:
            crew = override.crew_type
        equipment += override.equipment_add
        notes += override.safety_add
    if not has_location:
        notes += rules.no_location.safety_add
    return CrewPlan(crew_type=crew, equipment=_unique(equipment), safety_notes=_unique(notes))


def _field_path(location: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in location)


def load_work_order_rules(path: Path) -> WorkOrderRules:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as err:
        raise WorkOrderRulesError(f"{path}: can't read the rules file: {err}") from err
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as err:
        raise WorkOrderRulesError(f"{path}: not valid YAML: {err}") from err
    if not isinstance(data, dict):
        raise WorkOrderRulesError(f"{path}: the rules file must be a YAML mapping")
    try:
        return WorkOrderRules.model_validate(data)
    except ValidationError as err:
        problems = "; ".join(
            f"{_field_path(e['loc']) or '(top level)'}: {e['msg']}" for e in err.errors()
        )
        raise WorkOrderRulesError(f"{path}: {problems}") from err
