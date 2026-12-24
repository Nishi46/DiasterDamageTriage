"""The eval metrics, computed from plain values. Pure: no database, no files.

Every rate is a `Ratio` (numerator and denominator), so a results file can be re-checked by
hand. The definitions are the spec's "Metrics: exact definitions", with the plan's
reconciliations: urgent-in-top-k is out of min(k, urgent true incidents, open incidents), and
a "no damage" report (label `damage_type: null`, contracts R14) is correct only when it is
placed unclassified.
"""

import itertools
import math
import statistics
import uuid
from collections import Counter, defaultdict
from collections.abc import Collection, Hashable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Final

from app.domain.enums import DamageType
from app.domain.placement import is_low_confidence
from app.priority.ranking import DEFAULT_TOP_K, RankKey, rank, urgent_in_top_k

# Confusion matrix labels beyond the four damage types.
NO_EXTRACTION: Final = "no_extraction"  # the column: no succeeded extraction
NO_DAMAGE: Final = "no_damage"  # the row: the label says no damage (R14)

# D9 tuning buckets: [0, 0.4), [0.4, 0.7), [0.7, 1]. Part of the results format, not a setting.
CONFIDENCE_BUCKET_EDGES: Final = (0.0, 0.4, 0.7, 1.0)
P90: Final = 0.9

_TYPE_LABELS: Final = tuple(t.value for t in DamageType)


@dataclass(frozen=True, slots=True)
class Ratio:
    num: int
    den: int

    @property
    def value(self) -> float | None:
        """None when there is nothing to divide by (shown as "n/a")."""
        return self.num / self.den if self.den else None


@dataclass(frozen=True, slots=True)
class MergeScores:
    precision: Ratio
    recall: Ratio


def _pairs(n: int) -> int:
    return n * (n - 1) // 2


def pairwise[K: Hashable, P: Hashable, T: Hashable](
    predicted: Mapping[K, P], truth: Mapping[K, T]
) -> MergeScores:
    """Pairwise merge precision and recall over every unordered pair of reports in `truth`.

    A report missing from `predicted` stands alone. Counted from group sizes, not pairs.
    """
    by_predicted: Counter[object] = Counter()
    by_truth: Counter[T] = Counter()
    by_both: Counter[tuple[object, T]] = Counter()
    for report, true_id in truth.items():
        group: object = predicted.get(report, ("alone", report))
        by_predicted[group] += 1
        by_truth[true_id] += 1
        by_both[(group, true_id)] += 1
    true_positives = sum(_pairs(n) for n in by_both.values())
    return MergeScores(
        precision=Ratio(true_positives, sum(_pairs(n) for n in by_predicted.values())),
        recall=Ratio(true_positives, sum(_pairs(n) for n in by_truth.values())),
    )


@dataclass(frozen=True, slots=True)
class ReportPrediction:
    """One report: its labelled type and its current succeeded extraction, if any."""

    truth: DamageType | None  # None = "no damage" (R14)
    predicted: DamageType | None  # None = no succeeded extraction
    confidence: float | None  # None exactly when `predicted` is None

    def placed_unclassified(self, min_confidence: float) -> bool:
        return self.confidence is None or is_low_confidence(self.confidence, min_confidence)

    def correct(self, min_confidence: float) -> bool:
        if self.truth is None:
            return self.placed_unclassified(min_confidence)
        return self.predicted is self.truth


@dataclass(frozen=True, slots=True)
class TypeAccuracy:
    accuracy: Ratio
    no_damage: Ratio  # "no damage" reports placed unclassified / all of them
    # Rows: the four types, plus NO_DAMAGE when the split has such reports. Columns: the
    # extraction's type, or NO_EXTRACTION.
    confusion: dict[str, dict[str, int]]
    macro_f1: float | None  # over the types present in the truth or the predictions


def type_accuracy(cases: Sequence[ReportPrediction], *, min_confidence: float) -> TypeAccuracy:
    columns = (*_TYPE_LABELS, NO_EXTRACTION)
    rows = list(_TYPE_LABELS)
    if any(case.truth is None for case in cases):
        rows.append(NO_DAMAGE)
    confusion = {row: dict.fromkeys(columns, 0) for row in rows}
    for case in cases:
        row = NO_DAMAGE if case.truth is None else case.truth.value
        column = NO_EXTRACTION if case.predicted is None else case.predicted.value
        confusion[row][column] += 1

    no_damage = [case for case in cases if case.truth is None]
    return TypeAccuracy(
        accuracy=Ratio(sum(case.correct(min_confidence) for case in cases), len(cases)),
        no_damage=Ratio(
            sum(case.placed_unclassified(min_confidence) for case in no_damage), len(no_damage)
        ),
        confusion=confusion,
        macro_f1=_macro_f1(confusion),
    )


def _macro_f1(confusion: Mapping[str, Mapping[str, int]]) -> float | None:
    scores: list[float] = []
    for label in _TYPE_LABELS:
        true_positive = confusion[label][label]
        predicted = sum(row[label] for row in confusion.values())
        actual = sum(confusion[label].values())
        if predicted == 0 and actual == 0:
            continue
        # F1 = 2TP / (predicted + actual), which is 0 when either side has no hit.
        scores.append(2 * true_positive / (predicted + actual))
    return statistics.fmean(scores) if scores else None


def map_to_truth[K: Hashable, P: Hashable, T: Hashable](
    predicted: Mapping[K, P], truth: Mapping[K, T], received_at: Mapping[K, datetime]
) -> dict[P, T]:
    """Each predicted incident's true incident: the one most of its reports belong to.

    A tie goes to the tied true incident whose earliest report in this predicted incident
    arrived first (then the lower report key, so the answer never depends on input order).
    """
    members: defaultdict[P, list[K]] = defaultdict(list)
    for report, incident in predicted.items():
        if report in truth:
            members[incident].append(report)
    mapping: dict[P, T] = {}
    for incident, reports in members.items():
        counts = Counter(truth[r] for r in reports)
        most = max(counts.values())
        tied = {true_id for true_id, n in counts.items() if n == most}
        earliest = min(
            (r for r in reports if truth[r] in tied), key=lambda r: (received_at[r], str(r))
        )
        mapping[incident] = truth[earliest]
    return mapping


@dataclass(frozen=True, slots=True)
class UrgentInTop:
    score: Ratio  # hits / min(k, urgent true incidents, open incidents)
    hits: int  # also shown as "hits of k"
    k: int
    ranked: tuple[uuid.UUID, ...]


def urgent_in_top[T: Hashable](
    keys: Sequence[RankKey],
    mapping: Mapping[uuid.UUID, T],
    urgent: Collection[T],
    k: int = DEFAULT_TOP_K,
) -> UrgentInTop:
    """Urgent true incidents found in the top k of `rank(keys)` (the open incidents).

    Only the first predicted incident per urgent true incident counts; a duplicate takes a
    slot and scores nothing, which is the cost of a missed merge.
    """
    ranked = rank(keys)
    first_per_truth: dict[T, uuid.UUID] = {}
    for incident_id in ranked:
        true_id = mapping.get(incident_id)
        if true_id is not None and true_id in urgent:
            first_per_truth.setdefault(true_id, incident_id)
    hits = urgent_in_top_k(ranked, set(first_per_truth.values()), k)
    return UrgentInTop(
        score=Ratio(hits, min(k, len(urgent), len(ranked))),
        hits=hits,
        k=k,
        ranked=tuple(ranked),
    )


def apply_single_report_cap(
    keys: Sequence[RankKey], report_counts: Mapping[uuid.UUID, int], *, cap: int
) -> list[RankKey]:
    """D11, measured after the fact: `min(priority, cap)` for incidents with one report.

    The score is a capped sum, so a `min` on the final score equals the real cap.
    """
    return [
        replace(key, priority=min(key.priority, cap))
        if key.priority is not None and report_counts.get(key.incident_id) == 1
        else key
        for key in keys
    ]


@dataclass(frozen=True, slots=True)
class LocationError:
    median_m: float | None
    p90_m: float | None
    n: int


def _quantile(ordered: Sequence[float], q: float) -> float:
    """Linear interpolation between the closest ranks (numpy's default)."""
    position = q * (len(ordered) - 1)
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def location_error(distances_m: Sequence[float]) -> LocationError:
    if not distances_m:
        return LocationError(median_m=None, p90_m=None, n=0)
    ordered = sorted(distances_m)
    return LocationError(
        median_m=statistics.median(ordered), p90_m=_quantile(ordered, P90), n=len(ordered)
    )


@dataclass(frozen=True, slots=True)
class ConfidenceBucket:
    low: float
    high: float  # exclusive, except the last bucket, which includes it
    accuracy: Ratio


@dataclass(frozen=True, slots=True)
class ConfidenceTable:
    below: Ratio  # below EXTRACTION_MIN_CONFIDENCE / reports with a succeeded extraction
    buckets: tuple[ConfidenceBucket, ...]


def confidence_table(
    cases: Sequence[ReportPrediction],
    *,
    min_confidence: float,
    edges: Sequence[float] = CONFIDENCE_BUCKET_EDGES,
) -> ConfidenceTable:
    extracted = [case for case in cases if case.confidence is not None]
    buckets = []
    last = len(edges) - 2
    for index, (low, high) in enumerate(itertools.pairwise(edges)):
        inside = [
            case
            for case in extracted
            if case.confidence is not None
            and low <= case.confidence
            and (case.confidence < high or (index == last and case.confidence <= high))
        ]
        correct = sum(case.correct(min_confidence) for case in inside)
        buckets.append(ConfidenceBucket(low=low, high=high, accuracy=Ratio(correct, len(inside))))
    below = sum(
        case.confidence is not None and is_low_confidence(case.confidence, min_confidence)
        for case in extracted
    )
    return ConfidenceTable(below=Ratio(below, len(extracted)), buckets=tuple(buckets))
