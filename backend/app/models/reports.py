import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, Float, Index, Integer, Text
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._columns import (
    EMBEDDING_DIMENSIONS,
    EMPTY_OBJECT,
    NOW,
    TIMESTAMPTZ,
    UUID_DEFAULT,
    wgs84_point,
)


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=UUID_DEFAULT)
    client_submission_id: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    text: Mapped[str | None] = mapped_column(Text)
    photo_key: Mapped[str | None] = mapped_column(Text)
    audio_key: Mapped[str | None] = mapped_column(Text)
    location: Mapped[Any | None] = mapped_column(wgs84_point())
    location_accuracy_m: Mapped[float | None] = mapped_column(Float)
    location_source: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(Text)
    photo_taken_at: Mapped[datetime | None] = mapped_column(TIMESTAMPTZ)
    submitted_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ)
    received_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    deleted_at: Mapped[datetime | None] = mapped_column(TIMESTAMPTZ)

    __table_args__ = (
        CheckConstraint("source IN ('resident', 'simulator', 'eval')", name="ck_reports_source"),
        CheckConstraint(
            "location_source IN ('gps', 'exif', 'manual', 'landmark', 'none')",
            name="ck_reports_location_source",
        ),
        CheckConstraint(
            "nullif(btrim(text), '') IS NOT NULL OR photo_key IS NOT NULL OR audio_key IS NOT NULL",
            name="ck_reports_has_content",
        ),
        Index(
            "idx_reports_client_submission_id_unique",
            "client_submission_id",
            unique=True,
            postgresql_where=sql_text("deleted_at IS NULL"),
        ),
        Index(
            "idx_reports_location",
            "location",
            postgresql_using="gist",
            postgresql_where=sql_text("deleted_at IS NULL"),
        ),
        Index("idx_reports_content_hash", "content_hash"),
        Index(
            "idx_reports_deleted",
            "deleted_at",
            postgresql_where=sql_text("deleted_at IS NOT NULL"),
        ),
    )


class ReportExtraction(Base):
    __tablename__ = "report_extractions"

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=UUID_DEFAULT)
    report_id: Mapped[uuid.UUID] = mapped_column(UUID)
    status: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    prompt_version: Mapped[str] = mapped_column(Text)
    damage_type: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str | None] = mapped_column(Text)
    hazards: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=EMPTY_OBJECT)
    raw_output: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    embedding: Mapped[Any | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    embedding_model: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    source_extraction_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
    gemini_calls: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)

    __table_args__ = (
        CheckConstraint("status IN ('succeeded', 'failed')", name="ck_report_extractions_status"),
        CheckConstraint(
            "damage_type IS NULL OR damage_type IN "
            "('fallen_tree', 'flooding', 'road_damage', 'downed_line')",
            name="ck_report_extractions_damage_type",
        ),
        CheckConstraint(
            "severity IS NULL OR severity IN ('low', 'medium', 'high')",
            name="ck_report_extractions_severity",
        ),
        CheckConstraint(
            "embedding IS NULL OR embedding_model IS NOT NULL",
            name="ck_report_extractions_embedding_model",
        ),
        CheckConstraint("gemini_calls >= 0", name="ck_report_extractions_gemini_calls"),
        Index("idx_report_extractions_report_id", "report_id", sql_text("created_at DESC")),
        Index(
            "idx_report_extractions_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index(
            "idx_report_extractions_succeeded_unique",
            "report_id",
            "prompt_version",
            "embedding_model",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=sql_text("status = 'succeeded'"),
        ),
        Index(
            "idx_report_extractions_gemini_calls",
            "created_at",
            postgresql_where=sql_text("gemini_calls > 0"),
        ),
    )
