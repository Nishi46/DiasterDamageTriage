import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Float, Index, Integer, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._columns import (
    EMPTY_ARRAY,
    EMPTY_OBJECT,
    NOW,
    TIMESTAMPTZ,
    UUID_DEFAULT,
    wgs84_point,
)

OPEN_AND_ACTIVE = text("status = 'open' AND deleted_at IS NULL")
ACTIVE = text("deleted_at IS NULL")
DELETED = text("deleted_at IS NOT NULL")


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=UUID_DEFAULT)
    status: Mapped[str] = mapped_column(Text)
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
    damage_type: Mapped[str | None] = mapped_column(Text)
    centroid: Mapped[Any | None] = mapped_column(wgs84_point())
    radius_m: Mapped[float | None] = mapped_column(Float)
    priority: Mapped[int | None] = mapped_column(Integer)
    priority_reasons: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=EMPTY_ARRAY
    )
    report_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    closed_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    deleted_at: Mapped[datetime | None] = mapped_column(TIMESTAMPTZ)

    __table_args__ = (
        CheckConstraint("status IN ('open', 'merged', 'closed')", name="ck_incidents_status"),
        CheckConstraint(
            "(status = 'merged') = (merged_into_id IS NOT NULL)",
            name="ck_incidents_merged_into",
        ),
        CheckConstraint(
            "damage_type IS NULL OR damage_type IN "
            "('fallen_tree', 'flooding', 'road_damage', 'downed_line')",
            name="ck_incidents_damage_type",
        ),
        CheckConstraint(
            "(status = 'closed') = (closed_reason IS NOT NULL)",
            name="ck_incidents_closed_reason",
        ),
        CheckConstraint(
            "closed_reason IS NULL OR closed_reason IN "
            "('resolved', 'duplicate', 'not_actionable', 'invalid')",
            name="ck_incidents_closed_reason_value",
        ),
        Index(
            "idx_incidents_centroid_open",
            "centroid",
            postgresql_using="gist",
            postgresql_where=OPEN_AND_ACTIVE,
        ),
        Index(
            "idx_incidents_priority_open",
            text("priority DESC"),
            postgresql_where=OPEN_AND_ACTIVE,
        ),
        Index("idx_incidents_deleted", "deleted_at", postgresql_where=DELETED),
    )


class IncidentEvent(Base):
    __tablename__ = "incident_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=UUID_DEFAULT)
    incident_id: Mapped[uuid.UUID] = mapped_column(UUID)
    kind: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(Text)
    reverses_event_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=EMPTY_OBJECT)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)

    __table_args__ = (
        CheckConstraint(
            "kind IN ('create', 'merge', 'split', 'undo', 'status_change', "
            "'work_order_drafted', 'work_order_approved', 'work_order_rejected')",
            name="ck_incident_events_kind",
        ),
        CheckConstraint("actor IN ('system', 'dispatcher')", name="ck_incident_events_actor"),
        Index("idx_incident_events_incident_id", "incident_id", "created_at"),
        Index("idx_incident_events_created_at_id", "created_at", "id"),
    )


class IncidentReport(Base):
    __tablename__ = "incident_reports"

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=UUID_DEFAULT)
    report_id: Mapped[uuid.UUID] = mapped_column(UUID)
    incident_id: Mapped[uuid.UUID] = mapped_column(UUID)
    added_by_event_id: Mapped[uuid.UUID] = mapped_column(UUID)
    removed_by_event_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    deleted_at: Mapped[datetime | None] = mapped_column(TIMESTAMPTZ)

    __table_args__ = (
        CheckConstraint(
            "(removed_by_event_id IS NULL) = (deleted_at IS NULL)",
            name="ck_incident_reports_removed_together",
        ),
        Index(
            "idx_incident_reports_report_id_unique",
            "report_id",
            unique=True,
            postgresql_where=ACTIVE,
        ),
        Index("idx_incident_reports_incident_id_active", "incident_id", postgresql_where=ACTIVE),
        Index("idx_incident_reports_deleted", "deleted_at", postgresql_where=DELETED),
    )


class MergeBlock(Base):
    __tablename__ = "merge_blocks"

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=UUID_DEFAULT)
    report_a_id: Mapped[uuid.UUID] = mapped_column(UUID)
    report_b_id: Mapped[uuid.UUID] = mapped_column(UUID)
    created_by_event_id: Mapped[uuid.UUID] = mapped_column(UUID)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    deleted_at: Mapped[datetime | None] = mapped_column(TIMESTAMPTZ)

    __table_args__ = (
        CheckConstraint("report_a_id < report_b_id", name="ck_merge_blocks_ordered_pair"),
        Index(
            "idx_merge_blocks_pair_unique",
            "report_a_id",
            "report_b_id",
            unique=True,
            postgresql_where=ACTIVE,
        ),
        Index("idx_merge_blocks_deleted", "deleted_at", postgresql_where=DELETED),
    )
