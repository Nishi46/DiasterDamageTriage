"""Task 20: the storm generator is pure, seeded and shaped as "The storm" section says."""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import DamageType
from app.domain.geo import BBox, LonLat
from app.evals.dataset import distance_m
from app.storm.generate import (
    GPS_MAX_ACCURACY_M,
    GPS_MIN_ACCURACY_M,
    RESIDENT_MAX_DISTANCE_M,
    RESIDENT_MIN_DISTANCE_M,
    ContentItem,
    StormParams,
    StormPlanError,
    generate,
)

BBOX = BBox(min_lon=-121.95, min_lat=37.61, max_lon=-121.80, max_lat=37.71)
START = datetime(2026, 1, 15, 8, 0, tzinfo=UTC)
POOL = [
    ContentItem("tree-1", DamageType.FALLEN_TREE),
    ContentItem("tree-2", DamageType.FALLEN_TREE),
    ContentItem("flood-1", DamageType.FLOODING),
    ContentItem("road-1", DamageType.ROAD_DAMAGE),
    ContentItem("line-1", DamageType.DOWNED_LINE),
    ContentItem("none-1", None),
]


def _params(**overrides: object) -> StormParams:
    values: dict[str, object] = {
        "reports": 500,
        "duration_s": 600.0,
        "start": START,
        "time_scale": 36.0,
        "resubmit_rate": 0.05,
    }
    values.update(overrides)
    return StormParams(**values)  # type: ignore[arg-type]


def test_the_same_seed_gives_the_same_plan_and_another_seed_does_not() -> None:
    first = generate(_params(), POOL, BBOX, seed=42)
    assert generate(_params(), POOL, BBOX, seed=42) == first
    assert generate(_params(), POOL, BBOX, seed=43) != first


@pytest.mark.parametrize("reports", [1, 7, 50, 500])
def test_exactly_the_requested_number_of_reports(reports: int) -> None:
    plan = generate(_params(reports=reports), POOL, BBOX, seed=1)
    assert len(plan.reports) == reports
    assert [r.index for r in plan.reports] == list(range(reports))
    assert sum(len(v) for v in plan.reports_by_incident().values()) == reports


def test_report_counts_per_incident_follow_the_planned_shape() -> None:
    plan = generate(_params(reports=5000), POOL, BBOX, seed=3)
    sizes = Counter(len(v) for v in plan.reports_by_incident().values())
    incidents = sum(sizes.values())
    assert max(sizes) <= 10
    assert sizes[1] / incidents == pytest.approx(0.45, abs=0.05)
    assert sizes[2] / incidents == pytest.approx(0.22, abs=0.05)
    assert sizes[3] / incidents == pytest.approx(0.13, abs=0.05)


def test_every_point_is_in_the_bbox_and_residents_stand_5_to_80_m_away() -> None:
    plan = generate(_params(), POOL, BBOX, seed=5)
    incidents = {i.incident_id: i for i in plan.incidents}
    for incident in plan.incidents:
        assert BBOX.contains(LonLat(lon=incident.lon, lat=incident.lat))
    for report in plan.reports:
        assert BBOX.contains(LonLat(lon=report.lon, lat=report.lat))
        truth = incidents[report.incident_id]
        gap = distance_m(report.lat, report.lon, truth.lat, truth.lon)
        assert RESIDENT_MIN_DISTANCE_M - 0.5 <= gap <= RESIDENT_MAX_DISTANCE_M + 0.5
        assert GPS_MIN_ACCURACY_M <= report.accuracy_m <= GPS_MAX_ACCURACY_M


def test_most_incidents_lie_on_the_corridors() -> None:
    plan = generate(_params(reports=2000), POOL, BBOX, seed=8)
    on_corridor = sum(1 for i in plan.incidents if i.corridor is not None)
    assert on_corridor / len(plan.incidents) == pytest.approx(0.7, abs=0.07)
    assert {i.corridor for i in plan.incidents} - {None} <= {0, 1, 2, 3}


def test_the_arrival_peak_falls_between_30_and_50_percent_of_the_duration() -> None:
    plan = generate(_params(reports=2000), POOL, BBOX, seed=13)
    bins = Counter(int(r.offset_s / 600.0 * 10) for r in plan.reports)
    peak_bin = max(bins, key=lambda b: bins[b])
    assert 3 <= peak_bin <= 4
    assert all(0 <= r.offset_s <= 600.0 for r in plan.reports)


def test_reports_are_in_send_order_and_each_incident_starts_with_its_first() -> None:
    plan = generate(_params(), POOL, BBOX, seed=21)
    offsets = [r.offset_s for r in plan.reports]
    assert offsets == sorted(offsets)
    for incident_id, reports in plan.reports_by_incident().items():
        first = min(reports, key=lambda r: r.index)
        assert first.index == plan.first_report_index(incident_id)
        assert all(first.offset_s < r.offset_s for r in reports if r is not first)
        assert all(first.received_at < r.received_at for r in reports if r is not first)


@pytest.mark.parametrize(("reports", "rate"), [(500, 0.05), (50, 0.1), (37, 0.1), (10, 0.0)])
def test_resubmits_number_round_rate_times_n_and_half_come_within_1_s(
    reports: int, rate: float
) -> None:
    plan = generate(_params(reports=reports, resubmit_rate=rate), POOL, BBOX, seed=34)
    expected = round(rate * reports)
    assert len(plan.resubmits) == expected
    assert len({r.report_index for r in plan.resubmits}) == expected
    by_index = {r.index: r for r in plan.reports}
    gaps = [rs.offset_s - by_index[rs.report_index].offset_s for rs in plan.resubmits]
    fast = [g for g in gaps if 0 <= g <= 1.0]
    slow = [g for g in gaps if 5.0 <= g <= 30.0]
    assert len(fast) + len(slow) == expected
    assert abs(len(fast) - expected / 2) <= 0.5


def test_content_comes_only_from_cached_items_of_the_incidents_type() -> None:
    plan = generate(_params(), POOL, BBOX, seed=55)
    pool = {item.eval_id: item for item in POOL}
    incidents = {i.incident_id: i for i in plan.incidents}
    used = set()
    for report in plan.reports:
        item = pool[report.content_eval_id]
        assert item.damage_type is not None
        assert item.damage_type == incidents[report.incident_id].damage_type
        used.add(report.content_eval_id)
    assert "none-1" not in used
    assert {i.damage_type for i in plan.incidents} == set(DamageType)


def test_a_pool_with_one_type_makes_only_that_type() -> None:
    plan = generate(_params(reports=40), [ContentItem("flood-1", DamageType.FLOODING)], BBOX, 2)
    assert {i.damage_type for i in plan.incidents} == {DamageType.FLOODING}


def test_received_times_span_duration_times_time_scale() -> None:
    plan = generate(_params(), POOL, BBOX, seed=89)
    span = timedelta(seconds=600.0 * 36.0)
    for report in plan.reports:
        assert report.received_at == START + timedelta(seconds=report.offset_s * 36.0)
        assert START <= report.received_at <= START + span
    received = [r.received_at for r in plan.reports]
    assert max(received) - min(received) >= span * 0.7


def test_the_truth_maps_every_report_to_its_incident() -> None:
    plan = generate(_params(reports=60), POOL, BBOX, seed=144)
    truth = plan.truth()
    assert truth == {r.index: r.incident_id for r in plan.reports}
    grouped: dict[str, list[int]] = defaultdict(list)
    for index, incident_id in truth.items():
        grouped[incident_id].append(index)
    assert {k: sorted(v) for k, v in grouped.items()} == {
        k: sorted(r.index for r in v) for k, v in plan.reports_by_incident().items()
    }


@pytest.mark.parametrize(
    ("overrides", "pool"),
    [
        ({"reports": 0}, POOL),
        ({"duration_s": 0.0}, POOL),
        ({"time_scale": 0.0}, POOL),
        ({"resubmit_rate": 1.5}, POOL),
        ({}, [ContentItem("none-1", None)]),
        ({}, []),
    ],
)
def test_bad_input_is_refused(overrides: dict[str, object], pool: list[ContentItem]) -> None:
    with pytest.raises(StormPlanError):
        generate(_params(**overrides), pool, BBOX, seed=1)


def test_a_bbox_too_small_for_the_resident_noise_is_refused() -> None:
    tiny = BBox(min_lon=-121.9, min_lat=37.6, max_lon=-121.8999, max_lat=37.6001)
    with pytest.raises(StormPlanError):
        generate(_params(reports=5), POOL, tiny, seed=1)
