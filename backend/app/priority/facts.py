"""The facts the rules score, combined from an incident's active members.

Each member's current extraction (its newest succeeded row) puts it in one group:
- **confident** (`confidence >= min_confidence`): adds everything;
- **low confidence** (D9, below the threshold): adds the report count and `people_in_danger`
  only. Its hazards, water depth and severity come from the same doubtful run (contracts
  R13), while the 911 notice leans safe;
- **failed** (no succeeded extraction): adds the report count only.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from app.domain.enums import DamageType, Severity, WaterDepth
from app.domain.placement import is_low_confidence
from app.extraction.schema import ExtractionOutput, Hazards

# The boolean fields of `Hazards`, derived so a new hazard can't be missed by the rules.
HAZARD_FLAGS: Final[tuple[str, ...]] = tuple(
    name for name, info in Hazards.model_fields.items() if info.annotation is bool
)

_SEVERITY_ORDER: Final = (Severity.LOW, Severity.MEDIUM, Severity.HIGH)
_WATER_DEPTH_ORDER: Final = (WaterDepth.NONE, WaterDepth.SHALLOW, WaterDepth.DEEP)


@dataclass(frozen=True, slots=True)
class MemberFacts:
    report_id: uuid.UUID
    output: ExtractionOutput | None  # None: no succeeded extraction


@dataclass(frozen=True, slots=True)
class IncidentFacts:
    damage_type: DamageType | None  # the incident's cached type; None is unclassified
    report_count: int
    hazard_counts: Mapping[str, int]  # members reporting each flag in HAZARD_FLAGS
    max_severity: Severity | None
    worst_water_depth: WaterDepth
    people_in_danger: bool
    low_confidence: bool  # some succeeded extraction, and every one below the threshold


def build_facts(
    damage_type: DamageType | None, members: Sequence[MemberFacts], min_confidence: float
) -> IncidentFacts:
    outputs = [m.output for m in members if m.output is not None]
    confident = [o for o in outputs if not is_low_confidence(o.confidence, min_confidence)]
    severities = [o.severity for o in confident]
    depths = [o.hazards.water_depth for o in confident]
    return IncidentFacts(
        damage_type=damage_type,
        report_count=len(members),
        hazard_counts={
            flag: sum(1 for o in confident if getattr(o.hazards, flag)) for flag in HAZARD_FLAGS
        },
        max_severity=max(severities, key=_SEVERITY_ORDER.index) if severities else None,
        worst_water_depth=max(depths, key=_WATER_DEPTH_ORDER.index, default=WaterDepth.NONE),
        people_in_danger=any(o.people_in_danger for o in outputs),
        low_confidence=bool(outputs) and not confident,
    )
