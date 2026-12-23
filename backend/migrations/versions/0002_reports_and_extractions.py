"""reports and report_extractions.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE reports (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            client_submission_id TEXT NOT NULL,
            source TEXT NOT NULL
                CONSTRAINT ck_reports_source CHECK (source IN ('resident', 'simulator', 'eval')),
            text TEXT,
            photo_key TEXT,
            audio_key TEXT,
            location geography(Point, 4326),
            location_accuracy_m DOUBLE PRECISION,
            location_source TEXT NOT NULL
                CONSTRAINT ck_reports_location_source
                CHECK (location_source IN ('gps', 'exif', 'manual', 'landmark', 'none')),
            content_hash TEXT NOT NULL,
            photo_taken_at TIMESTAMPTZ,
            submitted_at TIMESTAMPTZ NOT NULL,
            received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            deleted_at TIMESTAMPTZ,
            -- Deliberately rejects text that is only whitespace: btrim makes it '' and
            -- nullif turns that into NULL, so such a report counts as having no content.
            CONSTRAINT ck_reports_has_content CHECK (
                nullif(btrim(text), '') IS NOT NULL
                OR photo_key IS NOT NULL
                OR audio_key IS NOT NULL
            )
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX idx_reports_client_submission_id_unique "
        "ON reports (client_submission_id) WHERE deleted_at IS NULL"
    )
    op.execute(
        "CREATE INDEX idx_reports_location ON reports USING GIST (location) "
        "WHERE deleted_at IS NULL"
    )
    op.execute("CREATE INDEX idx_reports_content_hash ON reports (content_hash)")
    op.execute(
        "CREATE INDEX idx_reports_deleted ON reports (deleted_at) WHERE deleted_at IS NOT NULL"
    )

    op.execute(
        """
        CREATE TABLE report_extractions (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            report_id UUID NOT NULL,
            status TEXT NOT NULL
                CONSTRAINT ck_report_extractions_status
                CHECK (status IN ('succeeded', 'failed')),
            model TEXT NOT NULL,
            prompt_version TEXT NOT NULL,
            damage_type TEXT
                CONSTRAINT ck_report_extractions_damage_type
                CHECK (damage_type IS NULL OR damage_type IN
                    ('fallen_tree', 'flooding', 'road_damage', 'downed_line')),
            severity TEXT
                CONSTRAINT ck_report_extractions_severity
                CHECK (severity IS NULL OR severity IN ('low', 'medium', 'high')),
            hazards JSONB NOT NULL DEFAULT '{}'::jsonb,
            raw_output JSONB,
            embedding vector(768),
            embedding_model TEXT,
            error TEXT,
            latency_ms INTEGER,
            source_extraction_id UUID,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_report_extractions_embedding_model
                CHECK (embedding IS NULL OR embedding_model IS NOT NULL)
        )
        """
    )
    op.execute(
        "CREATE INDEX idx_report_extractions_report_id "
        "ON report_extractions (report_id, created_at DESC)"
    )
    op.execute(
        "CREATE INDEX idx_report_extractions_embedding "
        "ON report_extractions USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS report_extractions")
    op.execute("DROP TABLE IF EXISTS reports")
