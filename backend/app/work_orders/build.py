"""A draft's structured fields, filled by rule from the incident, and the template
description. Pure: the manager reads the rows and passes them in.

Hazards are combined the way ranking combines them (`build_facts`): a flag is set when any
confident member reports it, the deepest water wins, and low-confidence members add
nothing (R13, D9). Locations come from the incident's cached centroid (R4).
"""

from collections import Counter
from collections.abc import Sequence
from typing import Final

from app.domain.enums import DamageType, WaterDepth
from app.domain.placement import is_low_confidence
from app.domain.work_orders import (
    DESCRIPTION_MAX_LENGTH,
    LLM_MAX_SUMMARIES,
    LOCATION_NOTE_MAX_LENGTH,
    TITLE_MAX_LENGTH,
    IncidentSnapshot,
    StructuredFields,
)
from app.extraction.schema import ExtractionOutput, Hazards
from app.priority.facts import HAZARD_FLAGS, MemberFacts, build_facts
from app.priority.scoring import TYPE_LABEL
from app.work_orders.rules import WorkOrderRules, crew_plan

UNCLASSIFIED_LABEL: Final = "Unclassified damage"
NO_NOTE_TITLE: Final = "location to confirm"
NO_NOTE_TEXT: Final = "the marked location"
NOT_RANKED: Final = "not ranked yet"
NO_HAZARDS: Final = "No hazards were reported."
ELLIPSIS: Final = "…"
HAZARD_WORDS: Final = {
    "road_blocked": "road blocked",
    "live_wire": "live wire",
    "structure_hit": "structure hit",
    "vehicle_involved": "vehicle involved",
}
WATER_WORDS: Final = {WaterDepth.SHALLOW: "shallow water", WaterDepth.DEEP: "deep water"}


def type_label(damage_type: DamageType | None) -> str:
    return UNCLASSIFIED_LABEL if damage_type is None else TYPE_LABEL[damage_type]


def reports_phrase(count: int) -> str:
    return f"{count} report" if count == 1 else f"{count} reports"


def join_words(words: Sequence[str]) -> str:
    """ "a", "a and b", "a, b and c"."""
    if len(words) <= 1:
        return "".join(words)
    return f"{', '.join(words[:-1])} and {words[-1]}"


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - len(ELLIPSIS)].rstrip() + ELLIPSIS


def confident_outputs(
    members: Sequence[MemberFacts], min_confidence: float
) -> list[ExtractionOutput]:
    """In the members' order (oldest `received_at` first, as the repository returns them)."""
    return [
        m.output
        for m in members
        if m.output is not None and not is_low_confidence(m.output.confidence, min_confidence)
    ]


def pick_location_note(hints: Sequence[str | None]) -> str | None:
    """The most common non-blank hint; a tie goes to the one seen first (the oldest)."""
    cleaned = [h.strip() for h in hints if h is not None and h.strip()]
    if not cleaned:
        return None
    counts = Counter(cleaned)
    best = max(cleaned, key=lambda h: (counts[h], -cleaned.index(h)))
    return best[:LOCATION_NOTE_MAX_LENGTH]


def build_title(damage_type: DamageType | None, note: str | None, report_count: int) -> str:
    label = type_label(damage_type)
    suffix = f" ({reports_phrase(report_count)})"
    prefix = f"{label} — "
    room = TITLE_MAX_LENGTH - len(prefix) - len(suffix)
    return f"{prefix}{_clip(note or NO_NOTE_TITLE, room)}{suffix}"


def combined_hazards(members: Sequence[MemberFacts], min_confidence: float) -> Hazards:
    facts = build_facts(None, members, min_confidence)
    return Hazards(
        **{flag: facts.hazard_counts[flag] > 0 for flag in HAZARD_FLAGS},
        water_depth=facts.worst_water_depth,
    )


def people_in_danger(members: Sequence[MemberFacts], min_confidence: float) -> bool:
    """Any member says so, low confidence included: the 911 notice leans safe (R13)."""
    return build_facts(None, members, min_confidence).people_in_danger


def build_structured(
    snapshot: IncidentSnapshot,
    members: Sequence[MemberFacts],
    rules: WorkOrderRules,
    min_confidence: float,
) -> StructuredFields:
    confident = confident_outputs(members, min_confidence)
    hazards = combined_hazards(members, min_confidence)
    note = pick_location_note([o.location_hint for o in confident])
    plan = crew_plan(
        rules, snapshot.damage_type, hazards, has_location=snapshot.location is not None
    )
    report_count = len(members)
    return StructuredFields(
        title=build_title(snapshot.damage_type, note, report_count),
        location_note=note,
        crew_type=plan.crew_type,
        equipment=plan.equipment,
        safety_notes=plan.safety_notes,
        damage_type=snapshot.damage_type,
        priority=snapshot.priority,
        priority_reasons=snapshot.priority_reasons,
        hazards=hazards,
        location=snapshot.location,
        radius_m=snapshot.radius_m,
        report_count=report_count,
        summaries=tuple(o.summary for o in confident[:LLM_MAX_SUMMARIES]),
    )


def hazard_words(hazards: Hazards) -> list[str]:
    words = [word for flag, word in HAZARD_WORDS.items() if getattr(hazards, flag)]
    water = WATER_WORDS.get(hazards.water_depth)
    return [*words, water] if water else words


def template_description(fields: StructuredFields) -> str:
    priority = NOT_RANKED if fields.priority is None else str(fields.priority)
    sentences = [
        f"{type_label(fields.damage_type)} reported at {fields.location_note or NO_NOTE_TEXT} "
        f"({reports_phrase(fields.report_count)}, priority {priority})."
    ]
    words = hazard_words(fields.hazards)
    sentences.append(f"Hazards: {join_words(words)}." if words else NO_HAZARDS)
    if fields.equipment:
        sentences.append(f"Bring: {join_words(list(fields.equipment))}.")
    if fields.safety_notes:
        sentences.append(fields.safety_notes[0])
    return _clip(" ".join(sentences), DESCRIPTION_MAX_LENGTH)
