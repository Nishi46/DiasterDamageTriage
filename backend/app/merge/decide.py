"""The merge decision for one report, as a pure function over the candidate rows.

The repository returns the active members of open incidents within the distance and time
window, of any type, nearest first and capped by `max_candidates`; the remaining checks run
here so the evidence can name the first one a member fails. A member outside the window
shows up only as the nearest rejected one, when no member is in range at all.
"""

import uuid
from collections.abc import Collection, Iterable, Mapping

from app.domain.merge import (
    CandidateIncident,
    Decision,
    FailedCheck,
    MemberMatch,
    MergeThresholds,
    RankedCandidate,
    RejectedMember,
)


def first_failed_check(match: MemberMatch, thresholds: MergeThresholds) -> FailedCheck | None:
    """None when the member passes every check, in `FAILED_CHECK_ORDER`."""
    if not match.same_type:
        return FailedCheck.DAMAGE_TYPE
    if match.distance_m > thresholds.max_distance_m:
        return FailedCheck.DISTANCE
    if match.time_gap_s > thresholds.time_window_s:
        return FailedCheck.TIME_WINDOW
    if not match.same_model or match.similarity is None:
        return FailedCheck.EMBEDDING_MODEL
    if match.similarity < thresholds.min_similarity:
        return FailedCheck.SIMILARITY
    if match.pair_blocked:
        return FailedCheck.BLOCKED
    return None


def decide(
    matches: Iterable[MemberMatch],
    incidents: Mapping[uuid.UUID, CandidateIncident],
    blocked_incident_ids: Collection[uuid.UUID],
    blocked_incident_pairs: Collection[frozenset[uuid.UUID]],
    thresholds: MergeThresholds,
) -> Decision:
    """`blocked_incident_ids`: incidents with any active member blocked with the report.
    `blocked_incident_pairs`: candidate pairs with a block between any of their members."""
    best: dict[uuid.UUID, MemberMatch] = {}
    rejected: list[RejectedMember] = []
    for match in matches:
        failed = first_failed_check(match, thresholds)
        if failed is None and match.incident_id in blocked_incident_ids:
            failed = FailedCheck.BLOCKED
        if failed is not None:
            rejected.append(RejectedMember(match, failed))
            continue
        current = best.get(match.incident_id)
        if current is None or _member_key(match) < _member_key(current):
            best[match.incident_id] = match

    if not best:
        nearest = min(rejected, key=lambda r: r.match.distance_m, default=None)
        return Decision(
            winner=None,
            survivor_id=None,
            absorbed_ids=(),
            runner_up=None,
            candidate_count=0,
            nearest_rejected=nearest,
        )

    ranked = sorted(
        (RankedCandidate(incident_id, match) for incident_id, match in best.items()),
        key=lambda c: (
            *_member_key(c.match),
            incidents[c.incident_id].oldest_received_at,
            c.incident_id,
        ),
    )
    winner = ranked[0]
    merged = [winner.incident_id]
    if thresholds.allow_incident_merge:
        for candidate in ranked[1:]:
            if not any(
                frozenset({candidate.incident_id, other}) in blocked_incident_pairs
                for other in merged
            ):
                merged.append(candidate.incident_id)
    survivor_id = min(
        merged,
        key=lambda i: (-incidents[i].active_count, incidents[i].oldest_received_at, i),
    )
    return Decision(
        winner=winner,
        survivor_id=survivor_id,
        absorbed_ids=tuple(i for i in merged if i != survivor_id),
        runner_up=ranked[1] if len(ranked) > 1 else None,
        candidate_count=len(ranked),
        nearest_rejected=None,
    )


def _member_key(match: MemberMatch) -> tuple[float, float]:
    # Highest similarity first, then the shortest distance. Passing members always have one.
    return (-(match.similarity or 0.0), match.distance_m)
