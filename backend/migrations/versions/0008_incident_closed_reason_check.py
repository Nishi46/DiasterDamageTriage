"""incidents.closed_reason: set exactly when the incident is closed, and one of four values.

Migration 0003 added the column without a CHECK. Feature 7's close and reopen now write it.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-24
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Copied from `ClosedReason` in app/domain/enums.py: migrations never import from `app`.
CLOSED_REASONS = ("resolved", "duplicate", "not_actionable", "invalid")
# Only a safety net: nothing closed an incident before Feature 7.
BACKFILL_REASON = "resolved"


def upgrade() -> None:
    op.execute(
        f"UPDATE incidents SET closed_reason = '{BACKFILL_REASON}' "
        "WHERE status = 'closed' AND closed_reason IS NULL"
    )
    # A reason on an incident that isn't closed would fail the check below.
    op.execute("UPDATE incidents SET closed_reason = NULL WHERE status <> 'closed'")
    op.execute(
        "ALTER TABLE incidents ADD CONSTRAINT ck_incidents_closed_reason "
        "CHECK ((status = 'closed') = (closed_reason IS NOT NULL))"
    )
    values = ", ".join(f"'{reason}'" for reason in CLOSED_REASONS)
    op.execute(
        "ALTER TABLE incidents ADD CONSTRAINT ck_incidents_closed_reason_value "
        f"CHECK (closed_reason IS NULL OR closed_reason IN ({values}))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE incidents DROP CONSTRAINT IF EXISTS ck_incidents_closed_reason_value")
    op.execute("ALTER TABLE incidents DROP CONSTRAINT IF EXISTS ck_incidents_closed_reason")
