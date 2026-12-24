from dataclasses import replace

import pytest

from app.domain.enums import DamageType, Severity, WaterDepth
from app.domain.incidents import PriorityReason, is_capped
from app.priority.facts import HAZARD_FLAGS, IncidentFacts
from app.priority.rules import DEFAULT_RULES_PATH, PriorityRules, load_rules
from app.priority.scoring import TYPE_LABEL, score

RULES = load_rules(DEFAULT_RULES_PATH)


def facts(
    damage_type: DamageType | None = DamageType.FALLEN_TREE,
    *,
    report_count: int = 1,
    hazards: dict[str, int] | None = None,
    severity: Severity | None = None,
    water: WaterDepth = WaterDepth.NONE,
    people_in_danger: bool = False,
    low_confidence: bool = False,
) -> IncidentFacts:
    return IncidentFacts(
        damage_type=damage_type,
        report_count=report_count,
        hazard_counts={flag: (hazards or {}).get(flag, 0) for flag in HAZARD_FLAGS},
        max_severity=severity,
        worst_water_depth=water,
        people_in_danger=people_in_danger,
        low_confidence=low_confidence,
    )


def R(code: str, label: str, points: int) -> PriorityReason:
    return PriorityReason(code=code, label=label, points=points)


def test_demo_tree_example() -> None:
    first = score(facts(severity=Severity.MEDIUM), RULES)
    second = score(
        facts(severity=Severity.HIGH, report_count=2, hazards={"road_blocked": 1}), RULES
    )

    assert first == (
        18,
        [
            R("TYPE_FALLEN_TREE", "Fallen tree", 10),
            R("SEVERITY_MEDIUM", "Rated medium severity", 8),
            R("SINGLE_REPORT", "Based on 1 report", 0),
        ],
    )
    assert second == (
        53,
        [
            R("ROAD_BLOCKED", "Road is blocked (1 of 2 reports)", 25),
            R("SEVERITY_HIGH", "Rated high severity", 15),
            R("TYPE_FALLEN_TREE", "Fallen tree", 10),
            R("MULTIPLE_REPORTS", "2 reports of this incident", 3),
        ],
    )


@pytest.mark.parametrize(
    ("incident", "code", "points"),
    [
        (facts(DamageType.DOWNED_LINE), "TYPE_DOWNED_LINE", 25),
        (facts(DamageType.FLOODING), "TYPE_FLOODING", 15),
        (facts(DamageType.ROAD_DAMAGE), "TYPE_ROAD_DAMAGE", 10),
        (facts(hazards={"live_wire": 1}), "LIVE_WIRE", 40),
        (facts(hazards={"road_blocked": 1}), "ROAD_BLOCKED", 25),
        (facts(hazards={"structure_hit": 1}), "STRUCTURE_HIT", 20),
        (facts(hazards={"vehicle_involved": 1}), "VEHICLE_INVOLVED", 15),
        (facts(water=WaterDepth.SHALLOW), "SHALLOW_WATER", 5),
        (facts(water=WaterDepth.DEEP), "DEEP_WATER", 20),
        (facts(severity=Severity.HIGH), "SEVERITY_HIGH", 15),
        (facts(severity=Severity.MEDIUM), "SEVERITY_MEDIUM", 8),
        (facts(report_count=3), "MULTIPLE_REPORTS", 6),
        (facts(low_confidence=True), "LOW_CONFIDENCE", 0),
        (facts(people_in_danger=True), "PEOPLE_IN_DANGER", 0),
    ],
)
def test_each_fact_emits_its_reason(incident: IncidentFacts, code: str, points: int) -> None:
    _, reasons = score(incident, RULES)

    assert {r.code: r.points for r in reasons}[code] == points


def test_type_labels_match_the_frontend() -> None:
    assert TYPE_LABEL == {
        DamageType.FALLEN_TREE: "Fallen tree",
        DamageType.FLOODING: "Flooding",
        DamageType.ROAD_DAMAGE: "Road damage",
        DamageType.DOWNED_LINE: "Downed line or pole",
    }


def test_unclassified_needs_review() -> None:
    priority, reasons = score(facts(None), RULES)

    assert priority == 20
    assert [r.code for r in reasons] == ["NEEDS_REVIEW", "SINGLE_REPORT"]


def test_all_flags_capped_at_max() -> None:
    everything = facts(
        DamageType.DOWNED_LINE,
        report_count=10,
        hazards=dict.fromkeys(HAZARD_FLAGS, 10),
        severity=Severity.HIGH,
        water=WaterDepth.DEEP,
        people_in_danger=True,
    )

    priority, reasons = score(everything, RULES)

    assert priority == 100
    assert sum(r.points for r in reasons) > 100
    assert is_capped(reasons, RULES.max_score)


def test_hazard_label_shows_agreement() -> None:
    _, reasons = score(facts(report_count=4, hazards={"live_wire": 1}), RULES)
    _, single = score(facts(hazards={"live_wire": 1}), RULES)

    assert R("LIVE_WIRE", "Live wire reported (1 of 4 reports)", 40) in reasons
    assert R("LIVE_WIRE", "Live wire reported", 40) in single


def test_corroboration_points() -> None:
    _, two = score(facts(report_count=2), RULES)
    _, ten = score(facts(report_count=10), RULES)
    _, one = score(facts(report_count=1), RULES)

    assert R("MULTIPLE_REPORTS", "2 reports of this incident", 3) in two
    assert R("MULTIPLE_REPORTS", "10 reports of this incident", 12) in ten
    assert "MULTIPLE_REPORTS" not in {r.code for r in one}


def test_people_in_danger_adds_no_points() -> None:
    plain = score(facts(severity=Severity.MEDIUM), RULES)
    flagged = score(
        facts(severity=Severity.MEDIUM, people_in_danger=True, low_confidence=True), RULES
    )

    assert flagged[0] == plain[0]
    assert [r.code for r in flagged[1][-3:]] == [
        "LOW_CONFIDENCE",
        "PEOPLE_IN_DANGER",
        "SINGLE_REPORT",
    ]
    assert flagged[1][-2].label == "Possible emergency — advise 911"


def test_informational_reasons_sort_after_zero_point_scored_reasons() -> None:
    rules = RULES.model_copy(update={"base_by_type": dict.fromkeys(RULES.base_by_type, 0)})

    _, reasons = score(facts(severity=Severity.HIGH, people_in_danger=True), rules)

    assert [r.code for r in reasons] == ["SEVERITY_HIGH", "PEOPLE_IN_DANGER", "SINGLE_REPORT"]


def test_severity_low_is_omitted() -> None:
    _, reasons = score(facts(severity=Severity.LOW), RULES)

    assert [r.code for r in reasons] == ["TYPE_FALLEN_TREE", "SINGLE_REPORT"]


@pytest.mark.parametrize(
    "incident",
    [
        facts(),
        facts(None, report_count=3, low_confidence=True),
        facts(DamageType.DOWNED_LINE, report_count=9, hazards=dict.fromkeys(HAZARD_FLAGS, 1)),
        facts(DamageType.FLOODING, water=WaterDepth.DEEP, severity=Severity.HIGH),
    ],
)
def test_reasons_sum_to_priority_or_above_when_capped(incident: IncidentFacts) -> None:
    priority, reasons = score(incident, RULES)
    total = sum(r.points for r in reasons)

    assert priority == min(total, RULES.max_score)
    assert len({r.code for r in reasons}) == len(reasons)


def test_score_is_deterministic() -> None:
    incident = facts(report_count=3, hazards={"road_blocked": 2, "live_wire": 1})

    assert score(incident, RULES) == score(replace(incident), RULES)


def test_rules_can_be_swapped() -> None:
    hazards = dict(RULES.hazards)
    hazards["live_wire"] = hazards["live_wire"].model_copy(update={"points": 10})
    tuned: PriorityRules = RULES.model_copy(update={"hazards": hazards})

    assert score(facts(hazards={"live_wire": 1}), RULES)[0] == 50
    assert score(facts(hazards={"live_wire": 1}), tuned)[0] == 20


def test_one_report_gets_the_single_report_reason_with_no_points() -> None:
    priority, reasons = score(facts(severity=Severity.MEDIUM), RULES)

    assert reasons[-1] == R("SINGLE_REPORT", "Based on 1 report", 0)
    # D11: scores are unchanged, so the demo's first report still scores 18.
    assert priority == 18


@pytest.mark.parametrize("report_count", [2, 3, 10])
def test_two_or_more_reports_get_no_single_report_reason(report_count: int) -> None:
    _, reasons = score(facts(report_count=report_count), RULES)

    assert "SINGLE_REPORT" not in {r.code for r in reasons}


def test_single_report_sorts_with_the_other_informational_reasons() -> None:
    _, reasons = score(facts(people_in_danger=True, low_confidence=True), RULES)

    assert [r.code for r in reasons][-3:] == ["LOW_CONFIDENCE", "PEOPLE_IN_DANGER", "SINGLE_REPORT"]
    assert len({r.code for r in reasons}) == len(reasons)
