"""system_flags: process-wide state the worker writes and the API reads (the extraction pause).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # No deleted_at, unlike the other tables: this is a key/value table whose rows are
    # overwritten in place (the pause is cleared by writing an empty value, never by
    # deleting the row), so there is nothing to soft-delete.
    op.execute(
        """
        CREATE TABLE system_flags (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            key TEXT NOT NULL,
            value JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX idx_system_flags_key_unique ON system_flags (key)")
    op.execute(
        "CREATE TRIGGER trg_system_flags_updated_at BEFORE UPDATE ON system_flags "
        "FOR EACH ROW EXECUTE FUNCTION update_updated_at()"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS system_flags")
