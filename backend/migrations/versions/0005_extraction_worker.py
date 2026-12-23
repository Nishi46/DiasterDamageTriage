"""report_extractions.gemini_calls and the extraction worker's indexes.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Model calls made for this row (a repair makes 2). The budget guard sums it, so copied
    # and replayed rows (0 calls) never count against the free-tier limit.
    op.execute(
        "ALTER TABLE report_extractions "
        "ADD COLUMN gemini_calls INTEGER NOT NULL DEFAULT 0 "
        "CONSTRAINT ck_report_extractions_gemini_calls CHECK (gemini_calls >= 0)"
    )
    # One succeeded extraction per report, prompt version and embedding model. Two workers
    # racing on one report can't both commit; the loser's transaction rolls back.
    op.execute(
        "CREATE UNIQUE INDEX idx_report_extractions_succeeded_unique "
        "ON report_extractions (report_id, prompt_version, embedding_model) "
        "NULLS NOT DISTINCT WHERE status = 'succeeded'"
    )
    op.execute(
        "CREATE INDEX idx_report_extractions_gemini_calls "
        "ON report_extractions (created_at) WHERE gemini_calls > 0"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_report_extractions_gemini_calls")
    op.execute("DROP INDEX IF EXISTS idx_report_extractions_succeeded_unique")
    op.execute("ALTER TABLE report_extractions DROP COLUMN IF EXISTS gemini_calls")
