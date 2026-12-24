"""The pure scoring function: `IncidentFacts` plus `PriorityRules` give a priority and reasons.

No I/O, randomness or clock. Reasons sort scored-first by points (highest first), then the
0-point informational ones, ties broken by code, so the order is the same on every run.
Each code appears at most once (the frontend keys rows by it).
"""

from collections.abc import Mapping
from typing import Final

from app.domain.enums import DamageType, WaterDepth
from app.domain.incidents import PriorityReason
from app.priority.facts import IncidentFacts
from app.priority.rules import PriorityRules, type_reason_code

# Matches the frontend's DAMAGE_TYPE_LABEL (frontend/src/lib/incidentLabels.ts).
TYPE_LABEL: Final[Mapping[DamageType, str]] = {
    DamageType.FALLEN_TREE: "Fallen tree",
    DamageType.FLOODING: "Flooding",
    DamageType.ROAD_DAMAGE: "Road damage",
    DamageType.DOWNED_LINE: "Downed line or pole",
}


def score(facts: IncidentFacts, rules: PriorityRules) -> tuple[int, list[PriorityReason]]:
    scored = [reason for reason in _scored_reasons(facts, rules) if reason.points > 0]
    informational = _informational_reasons(facts, rules)
    priority = min(rules.max_score, sum(reason.points for reason in scored))
    ordered = sorted(scored, key=lambda r: (-r.points, r.code)) + sorted(
        informational, key=lambda r: r.code
    )
    return priority, ordered


def _scored_reasons(facts: IncidentFacts, rules: PriorityRules) -> list[PriorityReason]:
    n = facts.report_count
    reasons: list[PriorityReason] = []

    if facts.damage_type is None:
        rule = rules.unclassified
        reasons.append(PriorityReason(rule.code, rule.label, rule.points))
    else:
        reasons.append(
            PriorityReason(
                type_reason_code(facts.damage_type),
                TYPE_LABEL[facts.damage_type],
                rules.base_points(facts.damage_type),
            )
        )

    for flag, rule in rules.hazards.items():
        k = facts.hazard_counts.get(flag, 0)
        if k >= 1:
            # Points aren't multiplied; the count shows how many members agreed.
            label = f"{rule.label} ({k} of {n} reports)" if n > 1 else rule.label
            reasons.append(PriorityReason(rule.code, label, rule.points))

    if facts.worst_water_depth is not WaterDepth.NONE:
        rule = rules.water_depth[facts.worst_water_depth.value]
        reasons.append(PriorityReason(rule.code, rule.label, rule.points))

    if facts.max_severity is not None:
        rule = rules.severity_rule(facts.max_severity)
        reasons.append(PriorityReason(rule.code, rule.label, rule.points))

    if n > 1:
        c = rules.corroboration
        points = min(c.points_per_extra_report * (n - 1), c.max_points)
        reasons.append(PriorityReason(c.code, c.label_template.format(n=n), points))

    return reasons


def _informational_reasons(facts: IncidentFacts, rules: PriorityRules) -> list[PriorityReason]:
    reasons: list[PriorityReason] = []
    if facts.low_confidence:
        rule = rules.informational.low_confidence
        reasons.append(PriorityReason(rule.code, rule.label, 0))
    if facts.people_in_danger:
        rule = rules.informational.people_in_danger
        reasons.append(PriorityReason(rule.code, rule.label, 0))
    if facts.report_count == 1:
        # D11: the priority rests on one report. `report_count` counts active links to
        # reports that aren't deleted, as everywhere else.
        rule = rules.informational.single_report
        reasons.append(PriorityReason(rule.code, rule.label, 0))
    return reasons
