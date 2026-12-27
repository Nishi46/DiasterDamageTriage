"""Work order reads, writes and locks (Feature 8). Never commits: the manager owns the
transaction. Locations are the incident's cached centroid, never `reports.location` (R4).

Every read leaves soft-deleted orders out. Every write bumps `work_orders.version` by one,
matches only a live draft, and none touches `incidents.version`.
"""

import uuid
from collections.abc import Collection, Mapping
from typing import Any, Final

from geoalchemy2 import Geometry
from sqlalchemy import Select, case, cast, exists, func, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, aliased

from app.domain.enums import (
    DamageType,
    DescriptionSource,
    IncidentStatus,
    LocationSource,
    WorkOrderStatus,
)
from app.domain.geo import LonLat
from app.domain.incident_detail import WorkOrderSummary
from app.domain.incidents import LatLon
from app.domain.work_orders import (
    DescriptionResult,
    IncidentSnapshot,
    LlmCall,
    StructuredFields,
    WorkOrderRecord,
)
from app.extraction.schema import Hazards
from app.models.incidents import Incident, IncidentReport
from app.models.work_orders import WorkOrder, WorkOrderLlmCall
from app.repositories.shared_sql import effective_locations, geography_point
from app.work_orders.stale import can_draft, staleness

_JSON_COLUMNS: Final = frozenset(
    {"equipment", "safety_notes", "edited_fields", "priority_reasons", "hazards"}
)
_LOCATION: Final = "location"
_DESCRIPTION: Final = "description"


def _point(location: LatLon | None) -> Any:
    return None if location is None else geography_point(LonLat(lon=location.lon, lat=location.lat))


def _structured_values(fields: StructuredFields) -> dict[str, Any]:
    """The rebuildable columns (without the description) as a draft or refresh writes them."""
    return {
        "title": fields.title,
        "location_note": fields.location_note,
        "crew_type": fields.crew_type,
        "equipment": list(fields.equipment),
        "safety_notes": list(fields.safety_notes),
        "damage_type": None if fields.damage_type is None else fields.damage_type.value,
        "priority": fields.priority,
        "priority_reasons": list(fields.priority_reasons),
        "hazards": fields.hazards.model_dump(mode="json"),
        _LOCATION: fields.location,
        "radius_m": fields.radius_m,
    }


def _description_values(description: DescriptionResult) -> dict[str, Any]:
    return {
        "description": description.text,
        "description_source": description.source.value,
        "description_model": description.model,
        "prompt_version": description.prompt_version,
    }


def _column_values(values: Mapping[str, Any]) -> dict[str, Any]:
    """Casts lists and dicts to JSONB and a location to a geography point."""
    out: dict[str, Any] = {}
    for name, value in values.items():
        if name == _LOCATION:
            out[name] = _point(value)
        elif name in _JSON_COLUMNS:
            out[name] = cast(value, JSONB)
        else:
            out[name] = value
    return out


def _order_query() -> Select[WorkOrder, Any, Any]:
    point = cast(WorkOrder.location, Geometry)
    return select(WorkOrder, func.ST_Y(point).label("lat"), func.ST_X(point).label("lon")).where(
        WorkOrder.deleted_at.is_(None)
    )


def _record(row: Any) -> WorkOrderRecord:
    order: WorkOrder = row[0]
    return WorkOrderRecord(
        id=order.id,
        incident_id=order.incident_id,
        incident_version=order.incident_version,
        incident_report_count=order.incident_report_count,
        status=WorkOrderStatus(order.status),
        version=order.version,
        title=order.title,
        description=order.description,
        description_source=DescriptionSource(order.description_source),
        description_model=order.description_model,
        prompt_version=order.prompt_version,
        damage_type=None if order.damage_type is None else DamageType(order.damage_type),
        priority=order.priority,
        priority_reasons=tuple(order.priority_reasons),
        hazards=Hazards.model_validate(order.hazards, strict=False),
        location=None if row.lat is None else LatLon(lat=row.lat, lon=row.lon),
        radius_m=order.radius_m,
        location_note=order.location_note,
        crew_type=order.crew_type,
        equipment=tuple(order.equipment),
        safety_notes=tuple(order.safety_notes),
        dispatcher_notes=order.dispatcher_notes,
        edited_fields=tuple(order.edited_fields),
        decided_by=order.decided_by,
        decided_at=order.decided_at,
        rejection_reason=order.rejection_reason,
        drafted_at=order.drafted_at,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


class WorkOrderNotDraft(RuntimeError):
    """A write matched no row: the order isn't a live draft. The manager checks this under
    the order's row lock first, so reaching it means a caller skipped that check."""

    def __init__(self, work_order_id: uuid.UUID) -> None:
        super().__init__(f"Work order {work_order_id} is not a live draft; nothing was written")
        self.work_order_id = work_order_id


class WorkOrderRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    # Reads

    def incident_snapshot(self, incident_id: uuid.UUID) -> IncidentSnapshot | None:
        """None when the incident is missing or soft-deleted."""
        point = cast(Incident.centroid, Geometry)
        # Same rule as the incident list (R4): the effective location with the best accuracy.
        best_source = (
            select(effective_locations.c.source)
            .select_from(IncidentReport)
            .join(effective_locations, effective_locations.c.report_id == IncidentReport.report_id)
            .where(
                IncidentReport.incident_id == Incident.id,
                IncidentReport.deleted_at.is_(None),
                effective_locations.c.location.is_not(None),
            )
            .order_by(effective_locations.c.accuracy_m.asc().nulls_last())
            .limit(1)
            .correlate(Incident)
            .scalar_subquery()
        )
        location_source = case(
            (Incident.centroid.is_(None), LocationSource.NONE.value),
            else_=func.coalesce(best_source, LocationSource.NONE.value),
        )
        row = self._session.execute(
            select(
                Incident.id,
                Incident.status,
                Incident.version,
                Incident.merged_into_id,
                Incident.report_count,
                Incident.damage_type,
                Incident.priority,
                Incident.priority_reasons,
                func.ST_Y(point).label("lat"),
                func.ST_X(point).label("lon"),
                Incident.radius_m,
                location_source.label("location_source"),
            ).where(Incident.id == incident_id, Incident.deleted_at.is_(None))
        ).one_or_none()
        if row is None:
            return None
        return IncidentSnapshot(
            id=row.id,
            status=IncidentStatus(row.status),
            version=row.version,
            merged_into_id=row.merged_into_id,
            report_count=row.report_count,
            damage_type=None if row.damage_type is None else DamageType(row.damage_type),
            priority=row.priority,
            priority_reasons=tuple(row.priority_reasons),
            location=None if row.lat is None else LatLon(lat=row.lat, lon=row.lon),
            radius_m=row.radius_m,
            location_source=LocationSource(row.location_source),
        )

    def by_id(self, work_order_id: uuid.UUID) -> WorkOrderRecord | None:
        row = self._session.execute(_order_query().where(WorkOrder.id == work_order_id)).first()
        return None if row is None else _record(row)

    def lock(self, work_order_id: uuid.UUID) -> WorkOrderRecord | None:
        """`FOR UPDATE` on the order row only. Callers that also lock the incident take it
        first (R1 step 2), so nothing ever locks an order and then an incident."""
        row = self._session.execute(
            _order_query().where(WorkOrder.id == work_order_id).with_for_update(of=WorkOrder)
        ).first()
        return None if row is None else _record(row)

    def active_draft_for(self, incident_id: uuid.UUID) -> WorkOrderRecord | None:
        row = self._session.execute(
            _order_query().where(
                WorkOrder.incident_id == incident_id,
                WorkOrder.status == WorkOrderStatus.DRAFT.value,
            )
        ).first()
        return None if row is None else _record(row)

    def latest_decided_for(self, incident_id: uuid.UUID) -> WorkOrderRecord | None:
        row = self._session.execute(
            _order_query()
            .where(
                WorkOrder.incident_id == incident_id,
                WorkOrder.status != WorkOrderStatus.DRAFT.value,
            )
            .order_by(WorkOrder.created_at.desc(), WorkOrder.id.desc())
            .limit(1)
        ).first()
        return None if row is None else _record(row)

    def slot_for(self, incident_id: uuid.UUID) -> WorkOrderRecord | None:
        """The order the incident page shows: the active draft, else the newest decided."""
        found = self.slot_with_approval(incident_id)
        return None if found is None else found[0]

    def slot_with_approval(self, incident_id: uuid.UUID) -> tuple[WorkOrderRecord, bool] | None:
        """The slot's order and whether an approved order matches the incident's current
        version, in one query. The unique partial index allows one active draft, so sorting
        drafts first picks it; otherwise the newest decided order."""
        approved = aliased(WorkOrder)
        current_version = (
            select(Incident.version)
            .where(Incident.id == incident_id, Incident.deleted_at.is_(None))
            .scalar_subquery()
        )
        approved_now = exists().where(
            approved.incident_id == incident_id,
            approved.status == WorkOrderStatus.APPROVED.value,
            approved.incident_version == current_version,
            approved.deleted_at.is_(None),
        )
        drafts_first = case((WorkOrder.status == WorkOrderStatus.DRAFT.value, 0), else_=1)
        row = self._session.execute(
            _order_query()
            .add_columns(approved_now.label("approved_now"))
            .where(WorkOrder.incident_id == incident_id)
            .order_by(drafts_first, WorkOrder.created_at.desc(), WorkOrder.id.desc())
            .limit(1)
        ).first()
        return None if row is None else (_record(row), bool(row.approved_now))

    def approved_at_version(self, incident_id: uuid.UUID, version: int) -> bool:
        return bool(
            self._session.scalar(
                select(
                    exists().where(
                        WorkOrder.incident_id == incident_id,
                        WorkOrder.status == WorkOrderStatus.APPROVED.value,
                        WorkOrder.incident_version == version,
                        WorkOrder.deleted_at.is_(None),
                    )
                )
            )
        )

    # Writes

    def insert_draft(
        self,
        *,
        incident_id: uuid.UUID,
        incident_version: int,
        fields: StructuredFields,
        description: DescriptionResult,
    ) -> uuid.UUID | None:
        """None when the incident already has an active draft (edge 8): the unique partial
        index turns the insert into a no-op instead of an error."""
        values = _column_values(
            {
                **_structured_values(fields),
                **_description_values(description),
                "incident_id": incident_id,
                "incident_version": incident_version,
                "incident_report_count": fields.report_count,
                "status": WorkOrderStatus.DRAFT.value,
            }
        )
        inserted: uuid.UUID | None = self._session.execute(
            pg_insert(WorkOrder)
            .values(**values)
            .on_conflict_do_nothing(
                index_elements=[WorkOrder.incident_id],
                index_where=(WorkOrder.status == WorkOrderStatus.DRAFT.value)
                & WorkOrder.deleted_at.is_(None),
            )
            .returning(WorkOrder.id)
        ).scalar_one_or_none()
        return inserted

    def record_llm_call(
        self, *, incident_id: uuid.UUID, work_order_id: uuid.UUID | None, call: LlmCall
    ) -> uuid.UUID:
        call_id: uuid.UUID = self._session.execute(
            pg_insert(WorkOrderLlmCall)
            .values(
                incident_id=incident_id,
                work_order_id=work_order_id,
                model=call.model,
                prompt_version=call.prompt_version,
                outcome=call.outcome.value,
                error=call.error,
            )
            .returning(WorkOrderLlmCall.id)
        ).scalar_one()
        return call_id

    def apply_update(
        self, work_order_id: uuid.UUID, values: Mapping[str, Any], *, edited: Collection[str]
    ) -> WorkOrderRecord:
        """Writes `values` (editable fields only; the manager checks) and `edited`."""
        return self._write(
            work_order_id, {**_column_values(values), "edited_fields": cast(list(edited), JSONB)}
        )

    def apply_refresh(
        self,
        work_order_id: uuid.UUID,
        *,
        fields: StructuredFields,
        description: DescriptionResult | None,
        incident_version: int,
        skip: Collection[str],
    ) -> WorkOrderRecord:
        """Rebuilds every field not in `skip` (the edited fields). `description` None leaves
        the stored description, with its source and model, as it is."""
        values = {k: v for k, v in _structured_values(fields).items() if k not in skip}
        if description is not None and _DESCRIPTION not in skip:
            values |= _description_values(description)
        return self._write(
            work_order_id,
            {
                **_column_values(values),
                "incident_version": incident_version,
                "incident_report_count": fields.report_count,
                "drafted_at": func.now(),
            },
        )

    def decide(
        self,
        work_order_id: uuid.UUID,
        *,
        status: WorkOrderStatus,
        actor: str,
        reason: str | None,
    ) -> WorkOrderRecord:
        return self._write(
            work_order_id,
            {
                "status": status.value,
                "decided_by": actor,
                "decided_at": func.now(),
                "rejection_reason": reason,
            },
        )

    def _write(self, work_order_id: uuid.UUID, values: Mapping[str, Any]) -> WorkOrderRecord:
        """Only a live draft is ever written (every write is an edit, refresh or decision)."""
        matched = self._session.execute(
            update(WorkOrder)
            .where(
                WorkOrder.id == work_order_id,
                WorkOrder.status == WorkOrderStatus.DRAFT.value,
                WorkOrder.deleted_at.is_(None),
            )
            .values(**values, version=WorkOrder.version + 1)
            .returning(WorkOrder.id)
            .execution_options(synchronize_session=False)
        ).first()
        if matched is None:
            raise WorkOrderNotDraft(work_order_id)
        record = self.by_id(work_order_id)
        if record is None:
            raise LookupError(f"No work order {work_order_id}")
        return record


class RepositoryWorkOrderSummaryReader:
    """Feature 7's `WorkOrderSummaryReader`: the incident page's slot. At most two queries:
    the slot's order (with whether an approved order matches the current version), then,
    when there is one, the incident."""

    def __init__(self, session: Session) -> None:
        self._repository = WorkOrderRepository(session)

    def summary_for(self, incident_id: uuid.UUID) -> WorkOrderSummary | None:
        repo = self._repository
        found = repo.slot_with_approval(incident_id)
        if found is None:
            return None
        slot, approved_now = found
        incident = repo.incident_snapshot(incident_id)
        draftable = (
            incident is not None
            and slot.status is not WorkOrderStatus.DRAFT
            and can_draft(
                incident_status=incident.status,
                has_active_draft=False,
                approved_at_current_version=approved_now,
            )
        )
        stale = staleness(slot, incident)
        return WorkOrderSummary(
            id=slot.id,
            status=slot.status.value,
            is_stale=stale.is_stale,
            stale_reason=None if stale.reason is None else stale.reason.value,
            drafted_at=slot.drafted_at,
            decided_by=slot.decided_by,
            decided_at=slot.decided_at,
            rejection_reason=slot.rejection_reason,
            description_source=slot.description_source.value,
            can_draft=draftable,
        )
