"""Priority bands and filter rules.

BAND_BOUNDARIES is the same table as frontend/src/lib/priority.test.ts: change both together.
"""

import pytest

from app.domain.enums import DamageType, IncidentStatus
from app.domain.incidents import (
    BAND_HIGH_MIN,
    BAND_MEDIUM_MIN,
    UNCLASSIFIED,
    DefaultPriorityScale,
    IncidentFilter,
    IncidentSort,
    PriorityBand,
    PriorityReason,
    SortDirection,
    SortField,
    is_capped,
    priority_band,
)

BAND_BOUNDARIES: list[tuple[int | None, PriorityBand | None]] = [
    (None, None),
    (0, PriorityBand.LOW),
    (39, PriorityBand.LOW),
    (40, PriorityBand.MEDIUM),
    (69, PriorityBand.MEDIUM),
    (70, PriorityBand.HIGH),
    (100, PriorityBand.HIGH),
]


@pytest.mark.parametrize(("priority", "band"), BAND_BOUNDARIES)
def test_priority_band_boundaries(priority: int | None, band: PriorityBand | None) -> None:
    assert priority_band(priority) is band


def test_band_constants() -> None:
    assert (BAND_HIGH_MIN, BAND_MEDIUM_MIN) == (70, 40)


def _reasons(*points: int) -> list[PriorityReason]:
    return [
        PriorityReason(code=f"R{i}", label=f"Reason {i}", points=p) for i, p in enumerate(points)
    ]


def test_is_capped_only_when_the_sum_exceeds_the_scale() -> None:
    assert is_capped(_reasons(60, 52), max_score=100) is True
    assert is_capped(_reasons(60, 40), max_score=100) is False
    assert is_capped(_reasons(30), max_score=100) is False


def test_empty_reasons_are_never_capped() -> None:
    assert is_capped([], max_score=100) is False


def test_default_priority_scale_is_100() -> None:
    assert DefaultPriorityScale().max_score() == 100


def test_filter_defaults_to_open_incidents_of_every_type() -> None:
    incident_filter = IncidentFilter()

    assert incident_filter.statuses == (IncidentStatus.OPEN,)
    assert incident_filter.damage_types == ()
    assert incident_filter.min_priority is None
    assert incident_filter.include_unranked is False


def test_filter_accepts_unclassified_with_real_types() -> None:
    incident_filter = IncidentFilter(damage_types=(UNCLASSIFIED, DamageType.FLOODING))

    assert incident_filter.damage_types == ("unclassified", "flooding")


@pytest.mark.parametrize("value", [-1, 101])
def test_filter_rejects_min_priority_outside_0_to_100(value: int) -> None:
    with pytest.raises(ValueError, match="min_priority"):
        IncidentFilter(min_priority=value)


def test_sort_defaults_to_priority_desc() -> None:
    assert IncidentSort() == IncidentSort(field=SortField.PRIORITY, direction=SortDirection.DESC)
