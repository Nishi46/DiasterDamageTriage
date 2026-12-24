"""incident_events cursor index for the dispatcher's live stream poller (Feature 4).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-24
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The stream reads `created_at > cursor - lookback ORDER BY created_at, id LIMIT n`.
    op.execute("CREATE INDEX idx_incident_events_created_at_id ON incident_events (created_at, id)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_incident_events_created_at_id")
