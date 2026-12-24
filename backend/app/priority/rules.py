"""The priority rules file: schema, validation and loading.

`rules.yaml` is checked once, at each composition root (api, worker, `recompute`). Any
problem raises `PriorityRulesError` naming the file and the field, so a bad edit stops the
process from starting instead of ranking with half a rule set.
"""

import string
from pathlib import Path
from typing import Annotated, Any, Final, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PositiveFloat,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from app.domain.enums import DamageType, Severity, WaterDepth
from app.domain.incidents import PRIORITY_MAX
from app.priority.facts import HAZARD_FLAGS

DEFAULT_RULES_PATH: Final = Path(__file__).resolve().parent / "rules.yaml"

# A reason label is one short line on the dispatcher's map card.
MAX_LABEL_LENGTH: Final = 80

Code = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]*$")]
Label = Annotated[str, StringConstraints(min_length=1, max_length=MAX_LABEL_LENGTH)]
Points = Annotated[int, Field(ge=0, strict=True)]

SCORED_WATER_DEPTHS: Final = frozenset(d.value for d in WaterDepth if d is not WaterDepth.NONE)


class PriorityRulesError(ValueError):
    """The rules file is missing or invalid. The message names the file and the field."""


def type_reason_code(damage_type: DamageType) -> str:
    return f"TYPE_{damage_type.value.upper()}"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ScoredRule(_Strict):
    code: Code
    label: Label
    points: Points


class InformationalRule(_Strict):
    code: Code
    label: Label


class Corroboration(_Strict):
    code: Code
    label_template: Label
    points_per_extra_report: Points
    max_points: Points

    @field_validator("label_template")
    @classmethod
    def _template_takes_n(cls, value: str) -> str:
        _check_template(value, "n")
        return value


class Informational(_Strict):
    low_confidence: InformationalRule
    people_in_danger: InformationalRule
    single_report: InformationalRule  # D11


class NearSensitiveSite(_Strict):
    enabled: bool
    code: Code
    label: Label
    points: Points
    radius_m: PositiveFloat

    @field_validator("enabled")
    @classmethod
    def _disabled_until_poi_data(cls, value: bool) -> bool:
        if value:
            raise ValueError("must be false until POI data exists (Feature 13)")
        return value

    @field_validator("label")
    @classmethod
    def _label_takes_place(cls, value: str) -> str:
        _check_template(value, "place")
        return value


class PriorityRules(_Strict):
    version: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    base_by_type: dict[str, Points]
    hazards: dict[str, ScoredRule]
    water_depth: dict[str, ScoredRule]
    severity: dict[str, ScoredRule]
    corroboration: Corroboration
    unclassified: ScoredRule
    informational: Informational
    near_sensitive_site: NearSensitiveSite
    max_score: int = Field(ge=1, le=PRIORITY_MAX, strict=True)

    @field_validator("base_by_type")
    @classmethod
    def _every_damage_type(cls, value: dict[str, int]) -> dict[str, int]:
        _check_keys(value, {t.value for t in DamageType})
        return value

    @field_validator("hazards")
    @classmethod
    def _every_hazard_flag(cls, value: dict[str, ScoredRule]) -> dict[str, ScoredRule]:
        _check_keys(value, set(HAZARD_FLAGS))
        return value

    @field_validator("water_depth")
    @classmethod
    def _every_scored_depth(cls, value: dict[str, ScoredRule]) -> dict[str, ScoredRule]:
        _check_keys(value, set(SCORED_WATER_DEPTHS))
        return value

    @field_validator("severity")
    @classmethod
    def _every_severity(cls, value: dict[str, ScoredRule]) -> dict[str, ScoredRule]:
        _check_keys(value, {s.value for s in Severity})
        return value

    @model_validator(mode="after")
    def _points_within_max_score(self) -> Self:
        for field, points in self._all_points():
            if points > self.max_score:
                raise ValueError(f"{field}: {points} points is above max_score {self.max_score}")
        return self

    @model_validator(mode="after")
    def _codes_unique(self) -> Self:
        seen: dict[str, str] = {}
        for field, code in self._all_codes():
            if code in seen:
                raise ValueError(f"duplicate code {code} in {seen[code]} and {field}")
            seen[code] = field
        return self

    def base_points(self, damage_type: DamageType) -> int:
        return self.base_by_type[damage_type.value]

    def severity_rule(self, severity: Severity) -> ScoredRule:
        return self.severity[severity.value]

    def _all_points(self) -> list[tuple[str, int]]:
        return [
            *((f"base_by_type.{k}", v) for k, v in self.base_by_type.items()),
            *((f"hazards.{k}", r.points) for k, r in self.hazards.items()),
            *((f"water_depth.{k}", r.points) for k, r in self.water_depth.items()),
            *((f"severity.{k}", r.points) for k, r in self.severity.items()),
            ("corroboration.max_points", self.corroboration.max_points),
            ("corroboration.points_per_extra_report", self.corroboration.points_per_extra_report),
            ("unclassified.points", self.unclassified.points),
            ("near_sensitive_site.points", self.near_sensitive_site.points),
        ]

    def _all_codes(self) -> list[tuple[str, str]]:
        return [
            *((f"base_by_type.{t.value}", type_reason_code(t)) for t in DamageType),
            *((f"hazards.{k}", r.code) for k, r in self.hazards.items()),
            *((f"water_depth.{k}", r.code) for k, r in self.water_depth.items()),
            *((f"severity.{k}", r.code) for k, r in self.severity.items()),
            ("corroboration.code", self.corroboration.code),
            ("unclassified.code", self.unclassified.code),
            ("informational.low_confidence.code", self.informational.low_confidence.code),
            ("informational.people_in_danger.code", self.informational.people_in_danger.code),
            ("informational.single_report.code", self.informational.single_report.code),
            ("near_sensitive_site.code", self.near_sensitive_site.code),
        ]

    @property
    def informational_codes(self) -> frozenset[str]:
        info = self.informational
        return frozenset(
            {info.low_confidence.code, info.people_in_danger.code, info.single_report.code}
        )


def _check_keys(value: dict[str, Any], expected: set[str]) -> None:
    missing = sorted(expected - value.keys())
    unknown = sorted(value.keys() - expected)
    problems = [f"missing {', '.join(missing)}"] if missing else []
    problems += [f"unknown {', '.join(unknown)}"] if unknown else []
    if problems:
        raise ValueError(
            f"keys must be exactly {', '.join(sorted(expected))}: {'; '.join(problems)}"
        )


def _check_template(template: str, field: str) -> None:
    """Only a bare `{field}` is allowed: no attribute, index, format spec or conversion, which
    would let a rules edit reach into the value's internals or pad a label without limit."""
    try:
        parts = list(string.Formatter().parse(template))
    except ValueError as err:
        raise ValueError(f"is not a valid template: {err}") from err
    found = False
    for _, name, spec, conversion in parts:
        if name is None:
            continue  # literal text only
        if name != field or spec or conversion is not None:
            raise ValueError(f"may use only {{{field}}}, with nothing after the name")
        found = True
    if not found:
        raise ValueError(f"must contain {{{field}}}")


def load_rules(path: Path) -> PriorityRules:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as err:
        raise PriorityRulesError(f"{path}: can't read the rules file: {err}") from err
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as err:
        raise PriorityRulesError(f"{path}: not valid YAML: {err}") from err
    if not isinstance(data, dict):
        raise PriorityRulesError(f"{path}: the rules file must be a YAML mapping")
    try:
        return PriorityRules.model_validate(data)
    except ValidationError as err:
        first = err.errors()[0]
        field = ".".join(str(part) for part in first["loc"])
        message = first["msg"].removeprefix("Value error, ")
        prefix = f"{path}: {field}: " if field else f"{path}: "
        raise PriorityRulesError(f"{prefix}{message}") from err
