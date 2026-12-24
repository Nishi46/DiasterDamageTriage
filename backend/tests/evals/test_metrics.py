"""Pure eval metrics (Feature 9 task 10). Every number here is worked out by hand."""

import random
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import DamageType
from app.evals.metrics import (
    NO_DAMAGE,
    NO_EXTRACTION,
    ReportPrediction,
    apply_single_report_cap,
    confidence_table,
    location_error,
    map_to_truth,
    pairwise,
    type_accuracy,
    urgent_in_top,
)
from app.priority.ranking import RankKey

T0 = datetime(2026, 1, 15, 8, 0, tzinfo=UTC)
TREE, FLOOD, ROAD, LINE = (
    DamageType.FALLEN_TREE,
    DamageType.FLOODING,
    DamageType.ROAD_DAMAGE,
    DamageType.DOWNED_LINE,
)


def _uuid(n: int) -> uuid.UUID:
    return uuid.UUID(int=n)


# --- pairwise merge precision and recall ---


def test_pairwise_perfect_grouping() -> None:
    truth = {"a": "T1", "b": "T1", "c": "T2"}
    predicted = {"a": "P1", "b": "P1", "c": "P2"}

    scores = pairwise(predicted, truth)

    assert (scores.precision.num, scores.precision.den) == (1, 1)
    assert (scores.recall.num, scores.recall.den) == (1, 1)
    assert scores.precision.value == 1.0


def test_pairwise_one_predicted_incident_mixing_two_true_ones() -> None:
    # Edge case 3: P1 holds a, b (T1) and c, d (T2); e (T2) is alone in P2.
    truth = {"a": "T1", "b": "T1", "c": "T2", "d": "T2", "e": "T2"}
    predicted = {"a": "P1", "b": "P1", "c": "P1", "d": "P1", "e": "P2"}

    scores = pairwise(predicted, truth)

    # Predicted pairs: C(4,2) = 6; true pairs: ab, cd, ce, de = 4; TP: ab, cd = 2.
    assert (scores.precision.num, scores.precision.den) == (2, 6)
    assert (scores.recall.num, scores.recall.den) == (2, 4)
    assert scores.precision.value == pytest.approx(1 / 3)
    assert scores.recall.value == 0.5


def test_pairwise_no_predicted_pairs_is_none() -> None:
    truth = {"a": "T1", "b": "T1"}
    predicted = {"a": "P1", "b": "P2"}

    scores = pairwise(predicted, truth)

    assert (scores.precision.num, scores.precision.den) == (0, 0)
    assert scores.precision.value is None
    assert (scores.recall.num, scores.recall.den) == (0, 1)
    assert scores.recall.value == 0.0


def test_pairwise_report_without_a_prediction_stands_alone() -> None:
    truth = {"a": "T1", "b": "T1", "c": "T1"}
    predicted = {"a": "P1", "b": "P1"}  # c has no active link

    scores = pairwise(predicted, truth)

    assert (scores.precision.num, scores.precision.den) == (1, 1)
    assert (scores.recall.num, scores.recall.den) == (1, 3)


def test_pairwise_ignores_predictions_outside_the_truth() -> None:
    truth = {"a": "T1", "b": "T2"}
    predicted = {"a": "P1", "b": "P2", "x": "P1"}

    scores = pairwise(predicted, truth)

    assert scores.precision.den == 0


# --- damage type accuracy ---


def test_type_accuracy_counts_missing_extraction_as_wrong_in_the_fifth_column() -> None:
    # Edge case 6.
    cases = [
        ReportPrediction(truth=TREE, predicted=TREE, confidence=0.9),
        ReportPrediction(truth=TREE, predicted=None, confidence=None),
        ReportPrediction(truth=FLOOD, predicted=FLOOD, confidence=0.8),
        ReportPrediction(truth=ROAD, predicted=FLOOD, confidence=0.8),
    ]

    result = type_accuracy(cases, min_confidence=0.5)

    assert (result.accuracy.num, result.accuracy.den) == (2, 4)
    assert result.confusion[TREE.value][NO_EXTRACTION] == 1
    assert result.confusion[TREE.value][TREE.value] == 1
    assert result.confusion[ROAD.value][FLOOD.value] == 1
    assert list(result.confusion[TREE.value]) == [
        TREE.value,
        FLOOD.value,
        ROAD.value,
        LINE.value,
        NO_EXTRACTION,
    ]
    assert NO_DAMAGE not in result.confusion  # no "no damage" reports in this split


def test_type_accuracy_low_confidence_keeps_the_extracted_type() -> None:
    # The spec compares the extraction's damage_type; confidence is reported separately.
    cases = [ReportPrediction(truth=LINE, predicted=LINE, confidence=0.2)]

    result = type_accuracy(cases, min_confidence=0.5)

    assert result.accuracy.num == 1


def test_no_damage_reports_are_correct_only_when_unclassified() -> None:
    # Contracts R14: no extraction or a low-confidence one places the report unclassified.
    cases = [
        ReportPrediction(truth=None, predicted=None, confidence=None),
        ReportPrediction(truth=None, predicted=TREE, confidence=0.3),
        ReportPrediction(truth=None, predicted=TREE, confidence=0.9),
    ]

    result = type_accuracy(cases, min_confidence=0.5)

    assert (result.accuracy.num, result.accuracy.den) == (2, 3)
    assert (result.no_damage.num, result.no_damage.den) == (2, 3)
    assert result.confusion[NO_DAMAGE][TREE.value] == 2
    assert result.confusion[NO_DAMAGE][NO_EXTRACTION] == 1


def test_macro_f1_over_the_four_types() -> None:
    cases = [
        ReportPrediction(truth=TREE, predicted=TREE, confidence=0.9),
        ReportPrediction(truth=TREE, predicted=FLOOD, confidence=0.9),
        ReportPrediction(truth=FLOOD, predicted=FLOOD, confidence=0.9),
        ReportPrediction(truth=ROAD, predicted=ROAD, confidence=0.9),
        ReportPrediction(truth=LINE, predicted=LINE, confidence=0.9),
    ]

    result = type_accuracy(cases, min_confidence=0.5)

    # tree: P 1, R 1/2 -> F1 2/3. flood: P 1/2, R 1 -> 2/3. road and line: 1.
    assert result.macro_f1 == pytest.approx((2 / 3 + 2 / 3 + 1 + 1) / 4)


def test_macro_f1_skips_types_absent_from_truth_and_predictions() -> None:
    cases = [ReportPrediction(truth=TREE, predicted=TREE, confidence=0.9)]

    assert type_accuracy(cases, min_confidence=0.5).macro_f1 == 1.0


def test_type_accuracy_of_nothing() -> None:
    result = type_accuracy([], min_confidence=0.5)

    assert result.accuracy.value is None
    assert result.macro_f1 is None


# --- mapping predicted incidents to true ones ---


def test_map_to_truth_takes_the_majority() -> None:
    predicted = {"a": "P1", "b": "P1", "c": "P1"}
    truth = {"a": "T1", "b": "T2", "c": "T2"}
    received = {"a": T0, "b": T0 + timedelta(minutes=1), "c": T0 + timedelta(minutes=2)}

    assert map_to_truth(predicted, truth, received) == {"P1": "T2"}


def test_map_to_truth_tie_goes_to_the_earliest_report() -> None:
    predicted = {"a": "P1", "b": "P1", "c": "P1", "d": "P1"}
    truth = {"a": "T1", "b": "T2", "c": "T1", "d": "T2"}
    received = {
        "a": T0 + timedelta(minutes=5),
        "b": T0 + timedelta(minutes=1),
        "c": T0 + timedelta(minutes=6),
        "d": T0 + timedelta(minutes=7),
    }

    assert map_to_truth(predicted, truth, received) == {"P1": "T2"}


def test_map_to_truth_tie_ignores_an_earlier_report_outside_the_tie() -> None:
    # The latest tied report (c) is T1's, so "latest wins" would give T1.
    predicted = {k: "P1" for k in "abcde"}
    truth = {"a": "T3", "b": "T1", "c": "T1", "d": "T2", "e": "T2"}
    received = {
        "a": T0,
        "b": T0 + timedelta(minutes=4),
        "c": T0 + timedelta(minutes=10),
        "d": T0 + timedelta(minutes=2),
        "e": T0 + timedelta(minutes=9),
    }

    assert map_to_truth(predicted, truth, received) == {"P1": "T2"}


def test_map_to_truth_tie_goes_to_the_earliest_not_the_latest_or_lowest_key() -> None:
    # Earliest tied report z is T1's; the latest (b), the lowest key (a) and the first in
    # input order (a) are all T2's, so only earliest-wins gives T1.
    predicted = {"a": "P1", "b": "P1", "y": "P1", "z": "P1"}
    truth = {"a": "T2", "b": "T2", "y": "T1", "z": "T1"}
    received = {
        "z": T0 + timedelta(minutes=1),
        "a": T0 + timedelta(minutes=2),
        "y": T0 + timedelta(minutes=3),
        "b": T0 + timedelta(minutes=4),
    }

    assert map_to_truth(predicted, truth, received) == {"P1": "T1"}


# --- urgent in the top k ---


def _key(n: int, priority: int | None, minutes: int) -> RankKey:
    return RankKey(_uuid(n), priority, T0 + timedelta(minutes=minutes))


def test_an_urgent_incident_split_in_two_counts_once() -> None:
    # Edge case 4: P1 and P2 both map to urgent U1; the duplicate wastes a slot.
    keys = [_key(1, 90, 0), _key(2, 85, 1), _key(3, 80, 2), _key(4, 10, 3)]
    mapping = {_uuid(1): "U1", _uuid(2): "U1", _uuid(3): "U2", _uuid(4): "N1"}

    result = urgent_in_top(keys, mapping, {"U1", "U2"}, k=10)

    assert result.hits == 2
    assert (result.score.num, result.score.den) == (2, 2)


def test_duplicates_push_an_urgent_incident_out_of_the_top_k() -> None:
    keys = [_key(1, 90, 0), _key(2, 85, 1), _key(3, 80, 2)]
    mapping = {_uuid(1): "U1", _uuid(2): "U1", _uuid(3): "U2"}

    result = urgent_in_top(keys, mapping, {"U1", "U2"}, k=2)

    assert (result.score.num, result.score.den) == (1, 2)
    assert result.k == 2


def test_denominator_is_the_number_of_urgent_incidents_when_fewer_than_k() -> None:
    # Edge case 10: 7 urgent true incidents, 15 open incidents -> out of 7.
    keys = [_key(n, 100 - n, n) for n in range(15)]
    mapping = {_uuid(n): (f"U{n}" if n < 7 else f"N{n}") for n in range(15)}
    urgent = {f"U{n}" for n in range(7)}

    result = urgent_in_top(keys, mapping, urgent, k=10)

    assert (result.score.num, result.score.den) == (7, 7)


def test_denominator_is_the_number_of_open_incidents_when_fewest() -> None:
    keys = [_key(1, 50, 0), _key(2, 40, 1)]
    mapping = {_uuid(1): "U1", _uuid(2): "U2"}

    result = urgent_in_top(keys, mapping, {"U1", "U2", "U3"}, k=10)

    assert (result.score.num, result.score.den) == (2, 2)


def test_ties_order_by_received_at_then_id_whatever_the_input_order() -> None:
    # Edge case 5: three incidents tie on priority; received_at and id decide.
    keys = [
        _key(3, 70, 5),
        _key(2, 70, 5),
        _key(1, 70, 9),
        _key(4, 70, 1),
        _key(5, None, 0),
    ]
    mapping = {_uuid(4): "U4", _uuid(2): "U2", _uuid(3): "N3", _uuid(1): "U1", _uuid(5): "U5"}
    urgent = {"U4", "U2", "U1", "U5"}
    results = set()
    for seed in range(5):
        shuffled = list(keys)
        random.Random(seed).shuffle(shuffled)
        result = urgent_in_top(shuffled, mapping, urgent, k=2)
        results.add((result.hits, result.ranked[:3]))

    # Ranked: 4 (oldest), then 2 before 3 (same time, lower id), then 1, then NULL priority.
    assert results == {(2, (_uuid(4), _uuid(2), _uuid(3)))}


def test_an_incident_without_a_mapping_is_not_urgent() -> None:
    keys = [_key(1, 90, 0)]

    result = urgent_in_top(keys, {}, {"U1"}, k=10)

    assert (result.score.num, result.score.den) == (0, 1)


def test_no_urgent_incidents_gives_no_score() -> None:
    result = urgent_in_top([_key(1, 90, 0)], {_uuid(1): "N1"}, set(), k=10)

    assert result.score.value is None


# --- the single-report cap (D11) ---


def test_cap_moves_a_single_report_70_below_a_two_report_65() -> None:
    single, double = _key(1, 70, 0), _key(2, 65, 1)
    counts = {_uuid(1): 1, _uuid(2): 2}
    mapping = {_uuid(1): "N1", _uuid(2): "U2"}

    before = urgent_in_top([single, double], mapping, {"U2"}, k=1)
    capped = apply_single_report_cap([single, double], counts, cap=60)
    after = urgent_in_top(capped, mapping, {"U2"}, k=1)

    assert before.hits == 0
    assert after.hits == 1
    assert after.ranked[0] == _uuid(2)
    assert [k.priority for k in capped] == [60, 65]


def test_cap_leaves_null_and_lower_priorities_alone() -> None:
    keys = [_key(1, None, 0), _key(2, 40, 0), _key(3, 70, 0)]
    counts = {_uuid(1): 1, _uuid(2): 1, _uuid(3): 3}

    capped = apply_single_report_cap(keys, counts, cap=60)

    assert [k.priority for k in capped] == [None, 40, 70]


# --- location error ---


def test_location_error_of_known_lists() -> None:
    odd = location_error([10.0, 30.0, 20.0, 50.0, 40.0])
    assert (odd.median_m, odd.n) == (30.0, 5)
    # Linear interpolation: rank 0.9 * 4 = 3.6 -> 40 + 0.6 * 10.
    assert odd.p90_m == pytest.approx(46.0)

    even = location_error([1.0, 2.0, 3.0, 4.0])
    assert even.median_m == 2.5
    assert even.p90_m == pytest.approx(3.7)


def test_location_error_of_one_and_of_none() -> None:
    one = location_error([12.5])
    assert (one.median_m, one.p90_m, one.n) == (12.5, 12.5, 1)

    empty = location_error([])
    assert (empty.median_m, empty.p90_m, empty.n) == (None, None, 0)


# --- confidence (D9) ---


def test_confidence_table_counts_below_threshold_and_buckets_accuracy() -> None:
    cases = [
        ReportPrediction(truth=TREE, predicted=TREE, confidence=0.1),
        ReportPrediction(truth=TREE, predicted=FLOOD, confidence=0.39),
        ReportPrediction(truth=TREE, predicted=TREE, confidence=0.4),
        ReportPrediction(truth=TREE, predicted=TREE, confidence=0.69),
        ReportPrediction(truth=TREE, predicted=TREE, confidence=0.7),
        ReportPrediction(truth=TREE, predicted=TREE, confidence=1.0),
        ReportPrediction(truth=TREE, predicted=None, confidence=None),  # not counted
    ]

    table = confidence_table(cases, min_confidence=0.5)

    assert (table.below.num, table.below.den) == (3, 6)
    assert [(b.low, b.high) for b in table.buckets] == [(0.0, 0.4), (0.4, 0.7), (0.7, 1.0)]
    assert [(b.accuracy.num, b.accuracy.den) for b in table.buckets] == [(1, 2), (2, 2), (2, 2)]


def test_confidence_exactly_at_the_threshold_is_not_below() -> None:
    cases = [ReportPrediction(truth=TREE, predicted=TREE, confidence=0.5)]

    assert confidence_table(cases, min_confidence=0.5).below.num == 0
