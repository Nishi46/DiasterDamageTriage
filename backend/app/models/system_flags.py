import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Index, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._columns import EMPTY_OBJECT, NOW, TIMESTAMPTZ, UUID_DEFAULT


class SystemFlag(Base):
    """One row per key. The worker and the API run as separate processes, so shared state
    such as the extraction pause lives here rather than in memory."""

    __tablename__ = "system_flags"

    id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=UUID_DEFAULT)
    key: Mapped[str] = mapped_column(Text)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=EMPTY_OBJECT)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMPTZ, server_default=NOW)

    __table_args__ = (Index("idx_system_flags_key_unique", "key", unique=True),)
