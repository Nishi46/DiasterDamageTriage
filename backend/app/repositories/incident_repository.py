"""Incident writes for placement. Never commits: the manager owns the transaction.

Locations come only from the `report_effective_locations` view (contract R4). Feature 5
extends this repository with its candidate search and membership changes.
"""

import uuid
from collections.abc import Sequence
from typing import Any

from geoalchemy2 import Geography, Geometry
from sqlalchemy import Float, Text, cast, column, func, insert, select, table, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.domain.enums import Actor, EventKind, IncidentStatus, LocationSource
from app.domain.geo import LonLat
from app.domain.placement import EffectiveLocation
from app.models.incidents import Incident, IncidentEvent, IncidentReport

# The view has no ORM model (migration 0004 defines it; Feature 13 replaces it).
effective_locations = table(
    "report_effective_locations",
    column("report_id"),
    column("location", Geography(geometry_type="POINT", srid=4326)),
    column("accuracy_m", Float),
    column("source", Text),
)


def _point(point: LonLat) -> Any:
    return cast(
        func.ST_SetSRID(func.ST_MakePoint(point.lon, point.lat), 4326),
        Geography(geometry_type="POINT", srid=4326),
    )


class IncidentRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def effective_location(self, report_id: uuid.UUID) -> EffectiveLocation | None:
        """None when the report has no location, or is missing or soft-deleted."""
        as_geometry = cast(effective_locations.c.location, Geometry)
        row = self._session.execute(
            select(
                func.ST_X(as_geometry).label("lon"),
                func.ST_Y(as_geometry).label("lat"),
                effective_locations.c.accuracy_m,
                effective_locations.c.source,
            ).where(
                effective_locations.c.report_id == report_id,
                effective_locations.c.location.is_not(None),
            )
        ).one_or_none()
        if row is None:
            return None
        return EffectiveLocation(
            point=LonLat(lon=row.lon, lat=row.lat),
            accuracy_m=row.accuracy_m,
            source=LocationSource(row.source),
        )

    def active_incident_for_report(self, report_id: uuid.UUID) -> uuid.UUID | None:
        incident_id: uuid.UUID | None = self._session.execute(
            select(IncidentReport.incident_id).where(
                IncidentReport.report_id == report_id, IncidentReport.deleted_at.is_(None)
            )
        ).scalar_one_or_none()
        return incident_id

    def insert_incident(
        self,
        *,
        damage_type: str | None,
        centroid: LonLat | None,
        radius_m: float | None,
        report_count: int,
    ) -> uuid.UUID:
        """A new open incident, unranked: priority NULL and no reasons until Feature 6."""
        incident_id: uuid.UUID = self._session.execute(
            insert(Incident)
            .values(
                status=IncidentStatus.OPEN.value,
                damage_type=damage_type,
                centroid=None if centroid is None else _point(centroid),
                radius_m=radius_m,
                report_count=report_count,
            )
            .returning(Incident.id)
        ).scalar_one()
        return incident_id

    def insert_event(
        self,
        incident_id: uuid.UUID,
        *,
        kind: EventKind,
        actor: Actor,
        evidence: dict[str, Any] | None = None,
    ) -> uuid.UUID:
        event_id: uuid.UUID = self._session.execute(
            insert(IncidentEvent)
            .values(
                incident_id=incident_id,
                kind=kind.value,
                actor=actor.value,
                evidence=evidence or {},
            )
            .returning(IncidentEvent.id)
        ).scalar_one()
        return event_id

    def insert_link(
        self, report_id: uuid.UUID, incident_id: uuid.UUID, *, added_by_event_id: uuid.UUID
    ) -> uuid.UUID:
        """Raises IntegrityError when the report already has an active link."""
        link_id: uuid.UUID = self._session.execute(
            insert(IncidentReport)
            .values(
                report_id=report_id,
                incident_id=incident_id,
                added_by_event_id=added_by_event_id,
            )
            .returning(IncidentReport.id)
        ).scalar_one()
        return link_id

    def set_priority(
        self,
        incident_ids: Sequence[uuid.UUID],
        *,
        priority: int | None,
        reasons: list[dict[str, Any]],
    ) -> None:
        if not incident_ids:
            return
        self._session.execute(
            update(Incident)
            .where(Incident.id.in_(incident_ids))
            .values(priority=priority, priority_reasons=cast(reasons, JSONB))
            .execution_options(synchronize_session=False)
        )
