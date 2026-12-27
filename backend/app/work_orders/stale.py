"""Staleness, refresh diffs and whether an incident can get a new draft. Pure.

Staleness is worked out on every read from `incident_version`, never stored, so it can't
drift (spec requirement 4). Only drafts can be stale.
"""

from typing import Any

from app.domain.enums import IncidentStatus, WorkOrderStatus
from app.domain.work_orders import (
    NOT_STALE,
    REBUILDABLE_FIELDS,
    IncidentSnapshot,
    RefreshChanges,
    Staleness,
    StaleReason,
    StructuredFields,
    WorkOrderRecord,
)

DESCRIPTION = "description"


def staleness(record: WorkOrderRecord, incident: IncidentSnapshot | None) -> Staleness:
    """`incident` is None when it's missing or soft-deleted."""
    if record.status is not WorkOrderStatus.DRAFT:
        return NOT_STALE
    if incident is None or incident.status is IncidentStatus.CLOSED:
        return Staleness(reason=StaleReason.INCIDENT_CLOSED)
    if incident.status is IncidentStatus.MERGED:
        return Staleness(reason=StaleReason.INCIDENT_MERGED, merged_into_id=incident.merged_into_id)
    if incident.version != record.incident_version:
        return Staleness(reason=StaleReason.INCIDENT_CHANGED)
    return NOT_STALE


def _stored(record: WorkOrderRecord) -> dict[str, Any]:
    return {name: getattr(record, name) for name in REBUILDABLE_FIELDS if name != DESCRIPTION}


def _rebuilt(fields: StructuredFields) -> dict[str, Any]:
    return {name: getattr(fields, name) for name in REBUILDABLE_FIELDS if name != DESCRIPTION}


def refresh_changes(
    record: WorkOrderRecord, rebuilt: StructuredFields, *, description: str | None
) -> RefreshChanges:
    """What a refresh changed (`updated`) and which edited fields it left alone although the
    rebuild differs (`kept`). `description` is the new text, or None when none was written
    (the dispatcher edited it, or the draft wasn't stale); an edited description is always
    listed as kept."""
    edited = set(record.edited_fields)
    old = _stored(record)
    new = _rebuilt(rebuilt)
    updated: list[str] = []
    kept: list[str] = []
    for name in REBUILDABLE_FIELDS:
        if name == DESCRIPTION:
            if DESCRIPTION in edited:
                kept.append(name)
            elif description is not None and description != record.description:
                updated.append(name)
            continue
        if old[name] == new[name]:
            continue
        (kept if name in edited else updated).append(name)
    return RefreshChanges(updated=tuple(updated), kept=tuple(kept))


def can_draft(
    *, incident_status: IncidentStatus, has_active_draft: bool, approved_at_current_version: bool
) -> bool:
    """Open, no draft, and no approved order for the incident as it is now (plan note 10)."""
    return (
        incident_status is IncidentStatus.OPEN
        and not has_active_draft
        and not approved_at_current_version
    )
