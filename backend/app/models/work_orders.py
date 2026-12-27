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

ACTIVE = text("deleted_at IS NULL")
DELETED = text("deleted_at IS NOT NULL")
ACTIVE_DRAFT = text("status = 'draft' AND deleted_at IS NULL")


class WorkOrder(Base):
    __tablename__ = "work_orders"

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=UUID_DEFAULT)
    incident_id: Mapped[uuid.UUID] = mapped_column(UUID)
    incident_version: Mapped[int] = mapped_column(Integer)
    incident_report_count: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    description_source: Mapped[str] = mapped_column(Text)
    description_model: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    damage_type: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[int | None] = mapped_column(Integer)
    priority_reasons: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=EMPTY_ARRAY
    )
    hazards: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=EMPTY_OBJECT)
    location: Mapped[Any | None] = mapped_column(wgs84_point())
    radius_m: Mapped[float | None] = mapped_column(Float)
    location_note: Mapped[str | None] = mapped_column(Text)
    crew_type: Mapped[str] = mapped_column(Text)
    equipment: Mapped[list[str]] = mapped_column(JSONB, server_default=EMPTY_ARRAY)
    safety_notes: Mapped[list[str]] = mapped_column(JSONB, server_default=EMPTY_ARRAY)
    dispatcher_notes: Mapped[str | None] = mapped_column(Text)
    edited_fields: Mapped[list[str]] = mapped_column(JSONB, server_default=EMPTY_ARRAY)
    decided_by: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(TIMESTAMPTZ)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    drafted_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    deleted_at: Mapped[datetime | None] = mapped_column(TIMESTAMPTZ)

    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'approved', 'rejected')", name="ck_work_orders_status"
        ),
        CheckConstraint(
            "description_source IN ('llm', 'template')",
            name="ck_work_orders_description_source",
        ),
        CheckConstraint(
            "damage_type IS NULL OR damage_type IN "
            "('fallen_tree', 'flooding', 'road_damage', 'downed_line')",
            name="ck_work_orders_damage_type",
        ),
        CheckConstraint(
            "(description_source = 'llm') "
            "= (description_model IS NOT NULL AND prompt_version IS NOT NULL)",
            name="ck_work_orders_llm_fields",
        ),
        CheckConstraint(
            "(status = 'draft' AND decided_by IS NULL AND decided_at IS NULL) "
            "OR (status <> 'draft' AND decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="ck_work_orders_decision",
        ),
        CheckConstraint(
            "(status = 'rejected') = (rejection_reason IS NOT NULL)",
            name="ck_work_orders_rejection_reason",
        ),
        CheckConstraint(
            "jsonb_typeof(equipment) = 'array' AND jsonb_typeof(safety_notes) = 'array' "
            "AND jsonb_typeof(edited_fields) = 'array' "
            "AND jsonb_typeof(priority_reasons) = 'array' "
            "AND jsonb_typeof(hazards) = 'object'",
            name="ck_work_orders_lists",
        ),
        Index(
            "idx_work_orders_incident_id_draft_unique",
            "incident_id",
            unique=True,
            postgresql_where=ACTIVE_DRAFT,
        ),
        Index(
            "idx_work_orders_incident_id",
            "incident_id",
            text("created_at DESC"),
            postgresql_where=ACTIVE,
        ),
        Index(
            "idx_work_orders_status",
            "status",
            text("updated_at DESC"),
            postgresql_where=ACTIVE,
        ),
        Index("idx_work_orders_deleted", "deleted_at", postgresql_where=DELETED),
    )


class WorkOrderLlmCall(Base):
    """One Gemini call for a work order description. Append-only; counted by the budget."""

    __tablename__ = "work_order_llm_calls"

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=UUID_DEFAULT)
    incident_id: Mapped[uuid.UUID] = mapped_column(UUID)
    work_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
    model: Mapped[str] = mapped_column(Text)
    prompt_version: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(Text)
    gemini_calls: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    deleted_at: Mapped[datetime | None] = mapped_column(TIMESTAMPTZ)

    __table_args__ = (
        CheckConstraint(
            "outcome IN ('succeeded', 'model_error', 'invalid_output')",
            name="ck_work_order_llm_calls_outcome",
        ),
        CheckConstraint("gemini_calls >= 0", name="ck_work_order_llm_calls_gemini_calls"),
        Index(
            "idx_work_order_llm_calls_created_at",
            "created_at",
            postgresql_where=text("gemini_calls > 0"),
        ),
        Index("idx_work_order_llm_calls_deleted", "deleted_at", postgresql_where=DELETED),
    )
