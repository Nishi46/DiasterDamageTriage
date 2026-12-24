"""Rules for an incident's cached fields that aren't plain SQL aggregates."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.domain.enums import DamageType
from app.domain.placement import is_low_confidence


@dataclass(frozen=True, slots=True)
class MemberExtraction:
    """An active member's current extraction; both None when it has none (unclassified)."""

    damage_type: str | None
    confidence: float | None
    received_at: datetime


def pick_damage_type(
    members: Sequence[MemberExtraction], min_confidence: float
) -> DamageType | None:
    """The most common trusted type; a tie goes to the type of the most recent report.
    Low-confidence runs (D9) and members without an extraction don't count."""
    counts: dict[str, int] = {}
    latest: dict[str, datetime] = {}
    for member in members:
        if member.damage_type is None or member.confidence is None:
            continue
        if is_low_confidence(member.confidence, min_confidence):
            continue
        counts[member.damage_type] = counts.get(member.damage_type, 0) + 1
        seen = latest.get(member.damage_type)
        if seen is None or member.received_at > seen:
            latest[member.damage_type] = member.received_at
    if not counts:
        return None
    return DamageType(max(counts, key=lambda t: (counts[t], latest[t])))
