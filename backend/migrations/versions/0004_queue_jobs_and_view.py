"""queue_jobs and the report_effective_locations view.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE queue_jobs (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            topic TEXT NOT NULL,
            payload JSONB NOT NULL,
            dedupe_key TEXT NOT NULL,
            status TEXT NOT NULL
                CONSTRAINT ck_queue_jobs_status
                CHECK (status IN ('pending', 'processing', 'done', 'failed')),
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL,
            run_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            locked_until TIMESTAMPTZ,
            locked_by TEXT,
            last_error TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX idx_queue_jobs_topic_dedupe_key_unique "
        "ON queue_jobs (topic, dedupe_key)"
    )
    op.execute(
        "CREATE INDEX idx_queue_jobs_claimable ON queue_jobs (topic, run_at) "
        "WHERE status IN ('pending', 'processing')"
    )
    op.execute(
        "CREATE TRIGGER trg_queue_jobs_updated_at BEFORE UPDATE ON queue_jobs "
        "FOR EACH ROW EXECUTE FUNCTION update_updated_at()"
    )

    # Feature 13 replaces this definition to add geocodes; every feature reads locations here.
    op.execute(
        """
        CREATE VIEW report_effective_locations AS
        SELECT
            id AS report_id,
            location,
            location_accuracy_m AS accuracy_m,
            location_source AS source
        FROM reports
        WHERE deleted_at IS NULL
        """
    )


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS report_effective_locations")
    op.execute("DROP TABLE IF EXISTS queue_jobs")
