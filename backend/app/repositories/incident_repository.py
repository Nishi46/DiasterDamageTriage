"""Incident writes for the merge engine: new incidents and events, membership links, the
R1 locks, merge blocks and the cached fields. Never commits: the manager owns the
transaction. The candidate search is in `MergeRepository`.

Locations come only from the `report_effective_locations` view (contract R4).
"""

import uuid
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Final

from geoalchemy2 import Geometry
from sqlalchemy import and_, case, cast, func, insert, select, text, true, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.domain.enums import (
    Actor,
    ClosedReason,
    EventKind,
    ExtractionStatus,
    IncidentStatus,
    LocationSource,
)
from app.domain.geo import LonLat
from app.domain.incident_detail import IncidentSummary
from app.domain.placement import EffectiveLocation
from app.merge.cached import MemberExtraction, pick_damage_type
from app.models.incidents import Incident, IncidentEvent, IncidentReport, MergeBlock
from app.models.reports import Report, ReportExtraction
from app.repositories.shared_sql import (
    CURRENT_EXTRACTION_ORDER,
    effective_locations,
    geography_point,
)

# The type lock's key for incidents and reports without a damage type (contracts R1).
UNCLASSIFIED_LOCK_KEY: Final = "unclassified"
_ACTIVE_BLOCK = text("deleted_at IS NULL")


@dataclass(frozen=True, slots=True)
class LockedIncident:
    id: uuid.UUID
    status: IncidentStatus
    damage_type: str | None
    version: int
    merged_into_id: uuid.UUID | None = None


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
        """A new open incident, not ranked yet: priority NULL and no reasons until the
        priority manager scores it in the same transaction."""
        incident_id: uuid.UUID = self._session.execute(
            insert(Incident)
            .values(
                status=IncidentStatus.OPEN.value,
                damage_type=damage_type,
                centroid=None if centroid is None else geography_point(centroid),
                radius_m=radius_m,
                report_count=report_count,
            )
            .returning(Incident.id)
        ).scalar_one()
        return incident_id

    def insert_empty_incident(self) -> uuid.UUID:
        """An incident with no members yet. The merge engine links its reports, then
        `recalculate_cached` fills in the type, centroid, radius and count."""
        return self.insert_incident(damage_type=None, centroid=None, radius_m=None, report_count=0)

    def insert_event(
        self,
        incident_id: uuid.UUID,
        *,
        kind: EventKind,
        actor: Actor,
        evidence: dict[str, Any] | None = None,
        reverses_event_id: uuid.UUID | None = None,
        event_id: uuid.UUID | None = None,
    ) -> uuid.UUID:
        """`event_id` lets two paired events name each other in their evidence."""
        ids = {} if event_id is None else {"id": event_id}
        inserted: uuid.UUID = self._session.execute(
            insert(IncidentEvent)
            .values(
                **ids,
                incident_id=incident_id,
                kind=kind.value,
                actor=actor.value,
                evidence=evidence or {},
                reverses_event_id=reverses_event_id,
            )
            .returning(IncidentEvent.id)
        ).scalar_one()
        return inserted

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

    # Locks and status (contracts R1). Membership changes take the type lock first, then
    # the incident rows in ascending ID order, so two operations can never deadlock.

    def lock_type(self, damage_type: str | None) -> None:
        """Held until the transaction ends; taking it twice in one transaction is a no-op."""
        key = f"merge:{damage_type or UNCLASSIFIED_LOCK_KEY}"
        self._session.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))

    def peek(self, incident_id: uuid.UUID) -> LockedIncident | None:
        """The incident without a lock: split and undo read its type to choose the type lock."""
        rows = self._lock_or_peek([incident_id], lock=False)
        return rows[0] if rows else None

    def lock_incidents(self, incident_ids: Collection[uuid.UUID]) -> list[LockedIncident]:
        """`FOR UPDATE` in ascending ID order. Missing and soft-deleted IDs are left out."""
        return self._lock_or_peek(incident_ids, lock=True)

    def _lock_or_peek(
        self, incident_ids: Collection[uuid.UUID], *, lock: bool
    ) -> list[LockedIncident]:
        if not incident_ids:
            return []
        query = (
            select(
                Incident.id,
                Incident.status,
                Incident.damage_type,
                Incident.version,
                Incident.merged_into_id,
            )
            .where(Incident.id.in_(incident_ids), Incident.deleted_at.is_(None))
            .order_by(Incident.id)
        )
        rows = self._session.execute(query.with_for_update() if lock else query).all()
        return [
            LockedIncident(
                id=row.id,
                status=IncidentStatus(row.status),
                damage_type=row.damage_type,
                version=row.version,
                merged_into_id=row.merged_into_id,
            )
            for row in rows
        ]

    def bump_versions(self, incident_ids: Collection[uuid.UUID]) -> None:
        if not incident_ids:
            return
        self._session.execute(
            update(Incident)
            .where(Incident.id.in_(incident_ids))
            .values(version=Incident.version + 1)
            .execution_options(synchronize_session=False)
        )

    def set_merged(self, absorbed_id: uuid.UUID, survivor_id: uuid.UUID) -> None:
        self._session.execute(
            update(Incident)
            .where(Incident.id == absorbed_id)
            .values(status=IncidentStatus.MERGED.value, merged_into_id=survivor_id)
            .execution_options(synchronize_session=False)
        )

    def reopen(self, incident_id: uuid.UUID) -> None:
        self._session.execute(
            update(Incident)
            .where(Incident.id == incident_id)
            .values(status=IncidentStatus.OPEN.value, merged_into_id=None)
            .execution_options(synchronize_session=False)
        )

    def set_status(
        self, incident_id: uuid.UUID, status: IncidentStatus, closed_reason: ClosedReason | None
    ) -> None:
        """Close (with a reason) or reopen (reason cleared). Migration 0008 rejects a closed
        incident without a reason and any other with one. The caller holds the row lock."""
        self._session.execute(
            update(Incident)
            .where(Incident.id == incident_id)
            .values(
                status=status.value,
                closed_reason=None if closed_reason is None else closed_reason.value,
            )
            .execution_options(synchronize_session=False)
        )

    def summaries(self, incident_ids: Collection[uuid.UUID]) -> list[IncidentSummary]:
        """In ascending ID order; missing and soft-deleted IDs are left out."""
        if not incident_ids:
            return []
        rows = self._session.execute(
            select(Incident.id, Incident.version, Incident.report_count, Incident.priority)
            .where(Incident.id.in_(incident_ids), Incident.deleted_at.is_(None))
            .order_by(Incident.id)
        ).all()
        return [
            IncidentSummary(
                id=row.id, version=row.version, report_count=row.report_count, priority=row.priority
            )
            for row in rows
        ]

    # Membership. A link is only ever inserted or soft-deleted with the event that removed it.

    def soft_delete_links(
        self,
        incident_id: uuid.UUID,
        report_ids: Collection[uuid.UUID],
        *,
        removed_by_event_id: uuid.UUID,
    ) -> list[uuid.UUID]:
        """Returns the reports that were active members and are now removed."""
        if not report_ids:
            return []
        moved = self._session.scalars(
            update(IncidentReport)
            .where(
                IncidentReport.incident_id == incident_id,
                IncidentReport.report_id.in_(report_ids),
                IncidentReport.deleted_at.is_(None),
            )
            .values(deleted_at=func.now(), removed_by_event_id=removed_by_event_id)
            .returning(IncidentReport.report_id)
            .execution_options(synchronize_session=False)
        )
        return list(moved)

    def insert_links(
        self,
        report_ids: Iterable[uuid.UUID],
        incident_id: uuid.UUID,
        *,
        added_by_event_id: uuid.UUID,
    ) -> None:
        """Raises IntegrityError when a report already has an active link."""
        values = [
            {"report_id": r, "incident_id": incident_id, "added_by_event_id": added_by_event_id}
            for r in report_ids
        ]
        if values:
            self._session.execute(insert(IncidentReport), values)

    def links_added_by(self, event_id: uuid.UUID, incident_id: uuid.UUID) -> list[uuid.UUID]:
        """The reports that event brought into the incident and that are still members."""
        return list(
            self._session.scalars(
                select(IncidentReport.report_id)
                .where(
                    IncidentReport.added_by_event_id == event_id,
                    IncidentReport.incident_id == incident_id,
                    IncidentReport.deleted_at.is_(None),
                )
                .order_by(IncidentReport.report_id)
            )
        )

    def active_report_ids(self, incident_id: uuid.UUID) -> list[uuid.UUID]:
        return list(
            self._session.scalars(
                select(IncidentReport.report_id)
                .where(
                    IncidentReport.incident_id == incident_id,
                    IncidentReport.deleted_at.is_(None),
                )
                .order_by(IncidentReport.report_id)
            )
        )

    def insert_blocks(
        self, pairs: Iterable[tuple[uuid.UUID, uuid.UUID]], event_id: uuid.UUID
    ) -> int:
        """Stores each pair sorted; pairs that are already blocked are skipped. Returns the
        number of new blocks. Blocks are never removed (contracts R2)."""
        values = [
            {"report_a_id": a, "report_b_id": b, "created_by_event_id": event_id}
            for a, b in sorted({tuple(sorted(pair)) for pair in pairs})
        ]
        if not values:
            return 0
        created = self._session.scalars(
            pg_insert(MergeBlock)
            .values(values)
            .on_conflict_do_nothing(
                index_elements=[MergeBlock.report_a_id, MergeBlock.report_b_id],
                index_where=_ACTIVE_BLOCK,
            )
            .returning(MergeBlock.id)
        )
        return len(list(created))

    # Cached fields: recalculated from the active members of open incidents. Merged
    # incidents keep their last values as history.

    def recalculate_cached(
        self, incident_ids: Collection[uuid.UUID], *, min_radius_m: float, min_confidence: float
    ) -> None:
        if not incident_ids:
            return
        open_ids = self._session.scalars(
            select(Incident.id).where(
                Incident.id.in_(incident_ids),
                Incident.status == IncidentStatus.OPEN.value,
                Incident.deleted_at.is_(None),
            )
        ).all()
        types = self._member_types(open_ids, min_confidence)
        for incident_id in open_ids:
            self._recalculate_one(incident_id, types.get(incident_id), min_radius_m)

    def _recalculate_one(
        self, incident_id: uuid.UUID, damage_type: str | None, min_radius_m: float
    ) -> None:
        active = and_(
            IncidentReport.incident_id == incident_id, IncidentReport.deleted_at.is_(None)
        )
        members = (
            select(effective_locations.c.location, effective_locations.c.accuracy_m)
            .select_from(IncidentReport)
            .join(
                effective_locations,
                and_(
                    effective_locations.c.report_id == IncidentReport.report_id,
                    effective_locations.c.location.is_not(None),
                ),
            )
            .where(active)
            .cte("members")
        )
        centre = select(
            cast(
                func.ST_Centroid(func.ST_Collect(cast(members.c.location, Geometry))),
                Incident.centroid.type,
            ).label("centroid")
        ).cte("centre")
        centroid = select(centre.c.centroid).scalar_subquery()
        spread = (
            select(
                func.max(
                    func.ST_Distance(centre.c.centroid, members.c.location)
                    + func.coalesce(members.c.accuracy_m, 0)
                )
            )
            .select_from(members)
            .join(centre, true())
            .scalar_subquery()
        )
        self._session.execute(
            update(Incident)
            .where(Incident.id == incident_id)
            .values(
                centroid=centroid,
                radius_m=case(
                    (centroid.is_(None), None), else_=func.greatest(min_radius_m, spread)
                ),
                # A soft-deleted report keeps its link but no longer counts, as in the
                # priority queries.
                report_count=select(func.count())
                .select_from(IncidentReport)
                .join(Report, Report.id == IncidentReport.report_id)
                .where(active, Report.deleted_at.is_(None))
                .scalar_subquery(),
                damage_type=damage_type,
            )
            .execution_options(synchronize_session=False)
        )

    def _member_types(
        self, incident_ids: Sequence[uuid.UUID], min_confidence: float
    ) -> dict[uuid.UUID, str | None]:
        if not incident_ids:
            return {}
        current = (
            select(
                ReportExtraction.damage_type,
                ReportExtraction.raw_output["confidence"].as_float().label("confidence"),
            )
            .where(
                ReportExtraction.report_id == IncidentReport.report_id,
                ReportExtraction.status == ExtractionStatus.SUCCEEDED.value,
            )
            .order_by(*CURRENT_EXTRACTION_ORDER)
            .limit(1)
            .lateral("current")
        )
        rows = self._session.execute(
            select(
                IncidentReport.incident_id,
                Report.received_at,
                current.c.damage_type,
                current.c.confidence,
            )
            .select_from(IncidentReport)
            .join(Report, Report.id == IncidentReport.report_id)
            .outerjoin(current, true())
            .where(
                IncidentReport.incident_id.in_(incident_ids),
                IncidentReport.deleted_at.is_(None),
            )
        ).all()
        members: dict[uuid.UUID, list[MemberExtraction]] = {}
        for row in rows:
            members.setdefault(row.incident_id, []).append(
                MemberExtraction(
                    damage_type=row.damage_type,
                    confidence=row.confidence,
                    received_at=row.received_at,
                )
            )
        found: dict[uuid.UUID, str | None] = {}
        for incident_id, extractions in members.items():
            picked = pick_damage_type(extractions, min_confidence)
            found[incident_id] = None if picked is None else picked.value
        return found
