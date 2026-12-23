"""Read model for the dispatcher's list and map.

Every query starts from one `matching` CTE so the list, the map (and, in week 2, the
counts) always agree on which incidents a filter selects. Locations come from the
incident's cached centroid and, for `location_source`, from the
`report_effective_locations` view (contract R4), never from `reports.location`.

Derived fields only look at *active* memberships (`incident_reports.deleted_at IS NULL`)
and at each report's *current* extraction: its newest succeeded row.
"""

import uuid
from collections.abc import Sequence
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    CTE,
    ColumnElement,
    Float,
    Select,
    String,
    and_,
    case,
    cast,
    column,
    false,
    func,
    literal,
    or_,
    select,
    table,
    true,
)
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session

from app.domain.enums import DamageType, ExtractionStatus, IncidentStatus, LocationSource
from app.domain.incidents import (
    UNCLASSIFIED,
    IncidentFilter,
    IncidentListPage,
    IncidentMapRow,
    IncidentMapRows,
    IncidentRow,
    IncidentSort,
    LatLon,
    PriorityReason,
    SortDirection,
    SortField,
)
from app.models.incidents import Incident, IncidentReport
from app.models.reports import Report, ReportExtraction

# The view has no ORM model (it's defined in migration 0004 and replaced by Feature 13).
effective_locations = table(
    "report_effective_locations",
    column("report_id"),
    column("location"),
    column("accuracy_m", Float),
    column("source", String),
)


class IncidentReadRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list(
        self, incident_filter: IncidentFilter, sort: IncidentSort, offset: int, limit: int
    ) -> IncidentListPage:
        matching = _matching(incident_filter)
        total = self._session.execute(select(func.count()).select_from(matching)).scalar_one()
        query = (
            _list_columns(matching).order_by(*_order_by(matching, sort)).offset(offset).limit(limit)
        )
        rows = [_to_row(row) for row in self._session.execute(query)]
        return IncidentListPage(rows=rows, total=total)

    def map(self, incident_filter: IncidentFilter, cap: int) -> IncidentMapRows:
        """The `cap` highest-priority located incidents; `truncated` when more matched."""
        matching = _matching(incident_filter)
        point = cast(matching.c.centroid, Geometry)
        query = (
            select(
                matching.c.id,
                func.ST_Y(point).label("lat"),
                func.ST_X(point).label("lon"),
                matching.c.radius_m,
                matching.c.priority,
                matching.c.damage_type,
                matching.c.report_count,
            )
            .where(matching.c.centroid.is_not(None))
            .order_by(matching.c.priority.desc().nulls_last(), matching.c.id)
            .limit(cap + 1)
        )
        found = self._session.execute(query).all()
        rows = [
            IncidentMapRow(
                id=row.id,
                lat=row.lat,
                lon=row.lon,
                radius_m=row.radius_m,
                priority=row.priority,
                damage_type=_damage_type(row.damage_type),
                report_count=row.report_count,
            )
            for row in found[:cap]
        ]
        return IncidentMapRows(rows=rows, truncated=len(found) > cap)


def _matching(incident_filter: IncidentFilter) -> CTE:
    conditions: list[ColumnElement[bool]] = [
        Incident.deleted_at.is_(None),
        Incident.status.in_([status.value for status in incident_filter.statuses]),
    ]
    if incident_filter.damage_types:
        conditions.append(_damage_type_condition(incident_filter.damage_types))
    if incident_filter.min_priority is not None:
        meets_minimum = Incident.priority >= incident_filter.min_priority
        conditions.append(
            or_(meets_minimum, Incident.priority.is_(None))
            if incident_filter.include_unranked
            else meets_minimum
        )
    return select(Incident).where(*conditions).cte("matching")


def _damage_type_condition(damage_types: Sequence[str]) -> ColumnElement[bool]:
    named = [value for value in damage_types if value != UNCLASSIFIED]
    options: list[ColumnElement[bool]] = []
    if named:
        options.append(Incident.damage_type.in_(named))
    if UNCLASSIFIED in damage_types:
        options.append(Incident.damage_type.is_(None))
    return or_(*options) if options else false()


_LINKED_REPORTS = IncidentReport.__table__.join(
    Report.__table__, Report.id == IncidentReport.report_id
)


def _active_reports(incident_id: ColumnElement[uuid.UUID]) -> ColumnElement[bool]:
    """Use with `select_from(_LINKED_REPORTS)`: the incident's active, undeleted reports."""
    return and_(
        IncidentReport.incident_id == incident_id,
        IncidentReport.deleted_at.is_(None),
        Report.deleted_at.is_(None),
    )


def _current_extraction_raw_output() -> Any:
    """Correlated on `reports.id`: the newest succeeded extraction's `raw_output`."""
    return (
        select(ReportExtraction.raw_output)
        .where(
            ReportExtraction.report_id == Report.id,
            ReportExtraction.status == ExtractionStatus.SUCCEEDED.value,
        )
        .order_by(ReportExtraction.created_at.desc(), ReportExtraction.id.desc())
        .limit(1)
        .lateral("current_extraction")
    )


def _list_columns(matching: CTE) -> Select[Any]:
    incident_id = matching.c.id

    oldest_received = (
        select(func.min(Report.received_at))
        .select_from(_LINKED_REPORTS)
        .where(_active_reports(incident_id))
        .scalar_subquery()
    )

    # The newest active report that has a current extraction. A report still waiting for
    # extraction is skipped rather than blanking the summary.
    current = _current_extraction_raw_output()
    summary = (
        select(current.c.raw_output["summary"].astext)
        .select_from(_LINKED_REPORTS.join(current, true()))
        .where(_active_reports(incident_id))
        .order_by(Report.received_at.desc(), Report.id.desc())
        .limit(1)
        .scalar_subquery()
    )

    flagged = _current_extraction_raw_output()
    people_in_danger = (
        select(literal(1))
        .select_from(_LINKED_REPORTS.join(flagged, true()))
        .where(
            _active_reports(incident_id),
            flagged.c.raw_output["people_in_danger"].astext == "true",
        )
        .exists()
    )

    most_precise_source = (
        select(effective_locations.c.source)
        .select_from(IncidentReport)
        .join(effective_locations, effective_locations.c.report_id == IncidentReport.report_id)
        .where(
            IncidentReport.incident_id == incident_id,
            IncidentReport.deleted_at.is_(None),
            effective_locations.c.location.is_not(None),
        )
        .order_by(effective_locations.c.accuracy_m.asc().nulls_last())
        .limit(1)
        .scalar_subquery()
    )
    location_source = case(
        (matching.c.centroid.is_(None), LocationSource.NONE.value),
        else_=func.coalesce(most_precise_source, LocationSource.NONE.value),
    )

    point = cast(matching.c.centroid, Geometry)
    return select(
        matching.c.id,
        matching.c.status,
        matching.c.damage_type,
        matching.c.priority,
        matching.c.priority_reasons,
        summary.label("summary"),
        func.ST_Y(point).label("lat"),
        func.ST_X(point).label("lon"),
        matching.c.radius_m,
        matching.c.report_count,
        people_in_danger.label("people_in_danger"),
        location_source.label("location_source"),
        matching.c.version,
        matching.c.created_at,
        matching.c.updated_at,
        oldest_received.label("oldest_received_at"),
    )


def _order_by(matching: CTE, sort: IncidentSort) -> list[ColumnElement[Any]]:
    descending = sort.direction is SortDirection.DESC
    if sort.field is SortField.PRIORITY:
        priority = matching.c.priority.desc() if descending else matching.c.priority.asc()
        # Unranked incidents are always last, and priority ties go to the oldest report
        # (contract R3: ordering uses received_at; Feature 6 breaks ties the same way).
        return [
            priority.nulls_last(),
            column("oldest_received_at").asc().nulls_last(),
            matching.c.id,
        ]
    timestamp = (
        matching.c.created_at if sort.field is SortField.CREATED_AT else matching.c.updated_at
    )
    return [timestamp.desc() if descending else timestamp.asc(), matching.c.id]


def _damage_type(value: str | None) -> DamageType | None:
    return DamageType(value) if value is not None else None


def _to_row(row: Row[Any]) -> IncidentRow:
    centroid = None if row.lat is None else LatLon(lat=row.lat, lon=row.lon)
    return IncidentRow(
        id=row.id,
        status=IncidentStatus(row.status),
        damage_type=_damage_type(row.damage_type),
        priority=row.priority,
        priority_reasons=tuple(
            PriorityReason(code=str(r["code"]), label=str(r["label"]), points=int(r["points"]))
            for r in row.priority_reasons
        ),
        summary=row.summary,
        centroid=centroid,
        radius_m=row.radius_m,
        report_count=row.report_count,
        people_in_danger=bool(row.people_in_danger),
        location_source=LocationSource(row.location_source),
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )
