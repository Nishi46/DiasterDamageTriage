import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Index, Integer, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._columns import NOW, TIMESTAMPTZ, UUID_DEFAULT


class QueueJob(Base):
    """Jobs are never deleted: done and failed rows are the audit trail for lost reports."""

    __tablename__ = "queue_jobs"

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=UUID_DEFAULT)
    topic: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    dedupe_key: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer)
    run_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    locked_until: Mapped[datetime | None] = mapped_column(TIMESTAMPTZ)
    locked_by: Mapped[str | None] = mapped_column(Text)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processing', 'done', 'failed')", name="ck_queue_jobs_status"
        ),
        Index("idx_queue_jobs_topic_dedupe_key_unique", "topic", "dedupe_key", unique=True),
        Index(
            "idx_queue_jobs_claimable",
            "topic",
            "run_at",
            postgresql_where=text("status IN ('pending', 'processing')"),
        ),
    )
