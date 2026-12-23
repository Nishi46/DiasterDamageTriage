"""Builds the dispatcher's list and map results from the read repository.

The order always comes from the repository; this layer only adds presentation fields
(priority band, capped flag) and paging metadata. It never re-ranks.
"""

from typing import Protocol

from app.domain.incidents import (
    IncidentFilter,
    IncidentListItem,
    IncidentListPage,
    IncidentListResult,
    IncidentMapPoint,
    IncidentMapResult,
    IncidentMapRows,
    IncidentSort,
    PriorityScale,
    is_capped,
    priority_band,
)


class IncidentReader(Protocol):
    def list(
        self, incident_filter: IncidentFilter, sort: IncidentSort, offset: int, limit: int
    ) -> IncidentListPage: ...

    def map(self, incident_filter: IncidentFilter, cap: int) -> IncidentMapRows: ...


class IncidentQueryManager:
    def __init__(
        self, *, repository: IncidentReader, priority_scale: PriorityScale, map_cap: int
    ) -> None:
        self._repository = repository
        self._priority_scale = priority_scale
        self._map_cap = map_cap

    def list(
        self, incident_filter: IncidentFilter, sort: IncidentSort, offset: int, limit: int
    ) -> IncidentListResult:
        page = self._repository.list(incident_filter, sort, offset, limit)
        max_score = self._priority_scale.max_score()
        items = [
            IncidentListItem(
                row=row,
                priority_band=priority_band(row.priority),
                priority_capped=is_capped(row.priority_reasons, max_score),
            )
            for row in page.rows
        ]
        return IncidentListResult(
            items=items,
            total=page.total,
            offset=offset,
            limit=limit,
            has_more=offset + len(items) < page.total,
        )

    def map(self, incident_filter: IncidentFilter) -> IncidentMapResult:
        found = self._repository.map(incident_filter, self._map_cap)
        return IncidentMapResult(
            items=[
                IncidentMapPoint(row=row, priority_band=priority_band(row.priority))
                for row in found.rows
            ],
            truncated=found.truncated,
        )
