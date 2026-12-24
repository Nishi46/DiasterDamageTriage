"""The manager adds presentation fields; it's tested against a fake repository."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.domain.enums import DamageType, IncidentStatus, LocationSource
from app.domain.incidents import (
    DefaultPriorityScale,
    IncidentCounts,
    IncidentFilter,
    IncidentListPage,
    IncidentMapRow,
    IncidentMapRows,
    IncidentRow,
    IncidentSort,
    PriorityBand,
    PriorityReason,
)
from app.managers.incident_query_manager import IncidentQueryManager

NOW = datetime(2026, 12, 22, 14, 0, tzinfo=UTC)


def _row(priority: int | None = 50, points: tuple[int, ...] = (), version: int = 1) -> IncidentRow:
    return IncidentRow(
        id=uuid.uuid4(),
        status=IncidentStatus.OPEN,
        damage_type=DamageType.FALLEN_TREE,
        priority=priority,
        priority_reasons=tuple(
            PriorityReason(code=f"R{i}", label=f"Reason {i}", points=p)
            for i, p in enumerate(points)
        ),
        summary="Tree down",
        centroid=None,
        radius_m=None,
        report_count=1,
        people_in_danger=False,
        location_source=LocationSource.NONE,
        version=version,
        created_at=NOW,
        updated_at=NOW,
    )


def _counts(total: int) -> IncidentCounts:
    return IncidentCounts(
        total=total,
        high=total,
        medium=0,
        low=0,
        not_ranked=0,
        not_ranked_hidden=1,
        may_be_emergency=0,
    )


@dataclass
class FakeRepository:
    rows: list[IncidentRow] = field(default_factory=list)
    total: int = 0
    map_rows: IncidentMapRows = field(default_factory=lambda: IncidentMapRows([], False))
    calls: list[tuple[object, ...]] = field(default_factory=list)

    def list(
        self, incident_filter: IncidentFilter, sort: IncidentSort, offset: int, limit: int
    ) -> IncidentListPage:
        self.calls.append(("list", incident_filter, sort, offset, limit))
        return IncidentListPage(rows=self.rows)

    def counts(self, incident_filter: IncidentFilter) -> IncidentCounts:
        self.calls.append(("counts", incident_filter))
        return _counts(self.total)

    def map(self, incident_filter: IncidentFilter, cap: int) -> IncidentMapRows:
        self.calls.append(("map", incident_filter, cap))
        return self.map_rows


def _manager(repo: FakeRepository, max_score: int = 100, cap: int = 2000) -> IncidentQueryManager:
    return IncidentQueryManager(
        repository=repo, priority_scale=DefaultPriorityScale(max_score), map_cap=cap
    )


def test_list_passes_paging_through_and_computes_has_more() -> None:
    repo = FakeRepository(rows=[_row(), _row()], total=5)
    incident_filter = IncidentFilter(min_priority=40)

    result = _manager(repo).list(incident_filter, IncidentSort(), offset=2, limit=2)

    assert repo.calls == [
        ("list", incident_filter, IncidentSort(), 2, 2),
        ("counts", incident_filter),
    ]
    assert (result.total, result.offset, result.limit) == (5, 2, 2)
    assert result.has_more is True


def test_has_more_is_false_at_the_boundary() -> None:
    repo = FakeRepository(rows=[_row(), _row()], total=4)

    result = _manager(repo).list(IncidentFilter(), IncidentSort(), offset=2, limit=2)

    assert result.has_more is False


def test_has_more_is_false_on_an_empty_page() -> None:
    result = _manager(FakeRepository()).list(IncidentFilter(), IncidentSort(), 0, 50)

    assert result.items == []
    assert result.has_more is False


def test_bands_and_null_priority() -> None:
    repo = FakeRepository(rows=[_row(82), _row(40), _row(None)], total=3)

    items = _manager(repo).list(IncidentFilter(), IncidentSort(), 0, 50).items

    assert [item.priority_band for item in items] == [PriorityBand.HIGH, PriorityBand.MEDIUM, None]


def test_capped_uses_the_priority_scale() -> None:
    capped = _row(100, points=(60, 52))
    exact = _row(100, points=(60, 40))
    repo = FakeRepository(rows=[capped, exact], total=2)

    items = _manager(repo, max_score=100).list(IncidentFilter(), IncidentSort(), 0, 50).items
    wider = _manager(repo, max_score=120).list(IncidentFilter(), IncidentSort(), 0, 50).items

    assert [item.priority_capped for item in items] == [True, False]
    assert [item.priority_capped for item in wider] == [False, False]


def test_rows_pass_through_unchanged() -> None:
    row = _row(70, points=(30, 15, 25), version=4)

    item = (
        _manager(FakeRepository(rows=[row], total=1))
        .list(IncidentFilter(), IncidentSort(), 0, 50)
        .items[0]
    )

    assert item.row is row
    assert [r.points for r in item.row.priority_reasons] == [30, 15, 25]
    assert item.row.version == 4


def test_map_uses_the_cap_and_adds_bands() -> None:
    rows = [
        IncidentMapRow(uuid.uuid4(), 37.66, -121.87, 20.0, 75, DamageType.FLOODING, 2),
        IncidentMapRow(uuid.uuid4(), 37.67, -121.88, None, None, None, 1),
    ]
    repo = FakeRepository(map_rows=IncidentMapRows(rows=rows, truncated=True))
    incident_filter = IncidentFilter()

    result = _manager(repo, cap=2).map(incident_filter)

    assert repo.calls == [("map", incident_filter, 2)]
    assert result.truncated is True
    assert [p.priority_band for p in result.items] == [PriorityBand.HIGH, None]
    assert [p.row for p in result.items] == rows


def test_list_carries_the_counts_and_takes_total_from_them() -> None:
    repo = FakeRepository(rows=[_row()], total=7)

    result = _manager(repo).list(IncidentFilter(), IncidentSort(), offset=0, limit=50)

    assert result.counts == _counts(7)
    assert result.total == result.counts.total == 7
