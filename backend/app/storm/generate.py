"""The storm plan: seeded incidents, reports, arrivals, resubmits and the ground truth.

Pure: no database, no clock, no I/O. The same parameters, pool, bbox and seed always give the
same plan, so a failing storm can be replayed exactly. Feature 11's hosted "Replay storm"
button reuses `generate`.

The shape ("The storm" section of the Feature 9 plan):
- incidents: 70% along 4 seeded corridor segments, 30% uniform in the town;
- reports per incident: 1 (45%), 2 (22%), 3 (13%), 4-10 (the rest), the last incident trimmed
  so the total is exactly `reports`;
- content: a cached dataset item of the incident's damage type;
- the resident stands 5-80 m from the true point on a random bearing, GPS accuracy 5-50 m;
- arrivals rise to a peak at about 40% of the duration, then tail off (a Beta(3, 4) curve);
- `received_at = start + offset * time_scale`;
- resubmits: `round(rate * reports)` distinct reports, half within 1 s of the first send,
  the rest 5-30 s later.
"""

import math
import random
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.domain.enums import DamageType
from app.domain.geo import BBox
from app.evals.dataset import EARTH_RADIUS_M, destination

CORRIDOR_COUNT = 4
CORRIDOR_SHARE = 0.7
# Reports per incident: (count, weight); the remaining weight is spread uniformly over 4-10.
SMALL_INCIDENT_WEIGHTS = ((1, 0.45), (2, 0.22), (3, 0.13))
LARGE_INCIDENT_MIN = 4
LARGE_INCIDENT_MAX = 10
RESIDENT_MIN_DISTANCE_M = 5.0
RESIDENT_MAX_DISTANCE_M = 80.0
GPS_MIN_ACCURACY_M = 5.0
GPS_MAX_ACCURACY_M = 50.0
# Beta(3, 4) has its mode at (3 - 1) / (3 + 4 - 2) = 0.4 and a longer right tail.
ARRIVAL_ALPHA = 3.0
ARRIVAL_BETA = 4.0
FAST_RESUBMIT_MAX_S = 1.0
SLOW_RESUBMIT_MIN_S = 5.0
SLOW_RESUBMIT_MAX_S = 30.0
INCIDENT_ID_PREFIX = "storm"
# Arrivals are at least this far apart, so no two share a send time or a `received_at`
# (timedelta keeps only microseconds).
MIN_ARRIVAL_GAP_S = 0.001


class StormPlanError(ValueError):
    """The parameters or the content pool can't make a storm."""


@dataclass(frozen=True, slots=True)
class ContentItem:
    """A dataset item whose content has a recorded cache success (the caller filters)."""

    eval_id: str
    damage_type: DamageType | None


@dataclass(frozen=True, slots=True)
class StormParams:
    reports: int
    duration_s: float
    start: datetime
    time_scale: float = 36.0
    resubmit_rate: float = 0.05

    def problems(self) -> list[str]:
        problems = []
        if self.reports < 1:
            problems.append("reports must be at least 1")
        if not (math.isfinite(self.duration_s) and self.duration_s > 0):
            problems.append("duration must be positive")
        if not (math.isfinite(self.time_scale) and self.time_scale > 0):
            problems.append("time_scale must be positive")
        if not 0 <= self.resubmit_rate <= 1:
            problems.append("resubmit_rate must be between 0 and 1")
        if self.start.tzinfo is None:
            problems.append("start must be timezone-aware")
        return problems


@dataclass(frozen=True, slots=True)
class StormIncident:
    incident_id: str
    damage_type: DamageType
    lat: float
    lon: float
    corridor: int | None


@dataclass(frozen=True, slots=True)
class StormReport:
    """One planned first send. `index` is its place in send order (the `<n>` of its ID)."""

    index: int
    incident_id: str
    content_eval_id: str
    lat: float
    lon: float
    accuracy_m: float
    offset_s: float
    received_at: datetime


@dataclass(frozen=True, slots=True)
class Resubmit:
    """A second send of report `report_index`, with the same ID, at `offset_s`."""

    report_index: int
    offset_s: float


@dataclass(frozen=True, slots=True)
class StormPlan:
    params: StormParams
    seed: int
    incidents: tuple[StormIncident, ...]
    reports: tuple[StormReport, ...]  # in send order
    resubmits: tuple[Resubmit, ...]  # in send order

    def truth(self) -> dict[int, str]:
        """Report index -> true storm incident, for the synthetic merge precision and recall."""
        return {r.index: r.incident_id for r in self.reports}

    def reports_by_incident(self) -> dict[str, list[StormReport]]:
        grouped: dict[str, list[StormReport]] = defaultdict(list)
        for report in self.reports:
            grouped[report.incident_id].append(report)
        return dict(grouped)

    def first_report_index(self, incident_id: str) -> int:
        return min(r.index for r in self.reports if r.incident_id == incident_id)


def _metres_to_degrees(bbox: BBox, metres: float) -> tuple[float, float]:
    """(dlon, dlat) covering `metres` everywhere in the bbox (the widest latitude is used)."""
    dlat = math.degrees(metres / EARTH_RADIUS_M)
    widest = max(abs(bbox.min_lat), abs(bbox.max_lat))
    dlon = math.degrees(metres / (EARTH_RADIUS_M * math.cos(math.radians(widest))))
    return dlon, dlat


def _inner_bbox(bbox: BBox) -> BBox:
    """The bbox shrunk so a resident up to the maximum distance away is still inside."""
    dlon, dlat = _metres_to_degrees(bbox, RESIDENT_MAX_DISTANCE_M)
    min_lon, max_lon = bbox.min_lon + dlon, bbox.max_lon - dlon
    min_lat, max_lat = bbox.min_lat + dlat, bbox.max_lat - dlat
    if min_lon >= max_lon or min_lat >= max_lat:
        raise StormPlanError("The town bbox is too small for the storm's resident noise")
    return BBox(min_lon=min_lon, min_lat=min_lat, max_lon=max_lon, max_lat=max_lat)


def _uniform_point(rng: random.Random, box: BBox) -> tuple[float, float]:
    return rng.uniform(box.min_lat, box.max_lat), rng.uniform(box.min_lon, box.max_lon)


def _incident_sizes(rng: random.Random, reports: int) -> list[int]:
    counts = [count for count, _ in SMALL_INCIDENT_WEIGHTS]
    weights = [weight for _, weight in SMALL_INCIDENT_WEIGHTS]
    counts.append(0)  # stands for "4-10"
    weights.append(1.0 - sum(weights))
    sizes: list[int] = []
    remaining = reports
    while remaining > 0:
        size = rng.choices(counts, weights)[0] or rng.randint(
            LARGE_INCIDENT_MIN, LARGE_INCIDENT_MAX
        )
        size = min(size, remaining)
        sizes.append(size)
        remaining -= size
    return sizes


def _arrival_offsets(rng: random.Random, n: int, duration_s: float) -> list[float]:
    offsets = sorted(rng.betavariate(ARRIVAL_ALPHA, ARRIVAL_BETA) * duration_s for _ in range(n))
    for i in range(1, n):  # strictly increasing, so "first" is never a tie
        offsets[i] = max(offsets[i], offsets[i - 1] + MIN_ARRIVAL_GAP_S)
    return offsets


def generate(
    params: StormParams, content_pool: Sequence[ContentItem], bbox: BBox, seed: int
) -> StormPlan:
    problems = params.problems()
    by_type: dict[DamageType, list[str]] = defaultdict(list)
    for item in sorted(content_pool, key=lambda i: i.eval_id):
        if item.damage_type is not None:
            by_type[item.damage_type].append(item.eval_id)
    if not by_type:
        problems.append("the content pool has no cached item with a damage type")
    if problems:
        raise StormPlanError("; ".join(problems))

    rng = random.Random(seed)
    inner = _inner_bbox(bbox)
    types = sorted(by_type)
    corridors = [
        (_uniform_point(rng, inner), _uniform_point(rng, inner)) for _ in range(CORRIDOR_COUNT)
    ]

    incidents: list[StormIncident] = []
    slots: list[str] = []  # one incident ID per planned report
    for number, size in enumerate(_incident_sizes(rng, params.reports)):
        corridor: int | None = None
        if rng.random() < CORRIDOR_SHARE:
            corridor = rng.randrange(CORRIDOR_COUNT)
            (lat_a, lon_a), (lat_b, lon_b) = corridors[corridor]
            t = rng.random()
            lat, lon = lat_a + t * (lat_b - lat_a), lon_a + t * (lon_b - lon_a)
        else:
            lat, lon = _uniform_point(rng, inner)
        incident_id = f"{INCIDENT_ID_PREFIX}-{number:04d}"
        incidents.append(StormIncident(incident_id, rng.choice(types), lat, lon, corridor))
        slots.extend([incident_id] * size)

    rng.shuffle(slots)
    offsets = _arrival_offsets(rng, params.reports, params.duration_s)
    incident_by_id = {i.incident_id: i for i in incidents}
    reports: list[StormReport] = []
    for index, (incident_id, offset) in enumerate(zip(slots, offsets, strict=True)):
        incident = incident_by_id[incident_id]
        gap = rng.uniform(RESIDENT_MIN_DISTANCE_M, RESIDENT_MAX_DISTANCE_M)
        lat, lon = destination(incident.lat, incident.lon, rng.uniform(0, 360), gap)
        reports.append(
            StormReport(
                index=index,
                incident_id=incident_id,
                content_eval_id=rng.choice(by_type[incident.damage_type]),
                lat=lat,
                lon=lon,
                accuracy_m=rng.uniform(GPS_MIN_ACCURACY_M, GPS_MAX_ACCURACY_M),
                offset_s=offset,
                received_at=params.start + timedelta(seconds=offset * params.time_scale),
            )
        )

    count = round(params.resubmit_rate * params.reports)
    chosen = rng.sample(range(params.reports), count)
    fast = (count + 1) // 2
    resubmits = [
        Resubmit(
            report_index=index,
            offset_s=reports[index].offset_s
            + (
                rng.uniform(0.0, FAST_RESUBMIT_MAX_S)
                if n < fast
                else rng.uniform(SLOW_RESUBMIT_MIN_S, SLOW_RESUBMIT_MAX_S)
            ),
        )
        for n, index in enumerate(chosen)
    ]
    resubmits.sort(key=lambda r: (r.offset_s, r.report_index))
    return StormPlan(params, seed, tuple(incidents), tuple(reports), tuple(resubmits))
