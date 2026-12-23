"""incidents, incident_events, incident_reports and merge_blocks.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES_WITH_UPDATED_AT = ("incidents", "incident_reports", "merge_blocks")


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE incidents (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            status TEXT NOT NULL
                CONSTRAINT ck_incidents_status CHECK (status IN ('open', 'merged', 'closed')),
            merged_into_id UUID,
            damage_type TEXT
                CONSTRAINT ck_incidents_damage_type
                CHECK (damage_type IS NULL OR damage_type IN
                    ('fallen_tree', 'flooding', 'road_damage', 'downed_line')),
            centroid geography(Point, 4326),
            radius_m DOUBLE PRECISION,
            priority INTEGER,
            priority_reasons JSONB NOT NULL DEFAULT '[]'::jsonb,
            report_count INTEGER NOT NULL DEFAULT 0,
            version INTEGER NOT NULL DEFAULT 1,
            closed_reason TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            deleted_at TIMESTAMPTZ,
            CONSTRAINT ck_incidents_merged_into
                CHECK ((status = 'merged') = (merged_into_id IS NOT NULL))
        )
        """
    )
    op.execute(
        "CREATE INDEX idx_incidents_centroid_open ON incidents USING GIST (centroid) "
        "WHERE status = 'open' AND deleted_at IS NULL"
    )
    op.execute(
        "CREATE INDEX idx_incidents_priority_open ON incidents (priority DESC) "
        "WHERE status = 'open' AND deleted_at IS NULL"
    )
    op.execute(
        "CREATE INDEX idx_incidents_deleted ON incidents (deleted_at) WHERE deleted_at IS NOT NULL"
    )

    op.execute(
        """
        CREATE TABLE incident_events (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            incident_id UUID NOT NULL,
            kind TEXT NOT NULL
                CONSTRAINT ck_incident_events_kind CHECK (kind IN (
                    'create', 'merge', 'split', 'undo', 'status_change',
                    'work_order_drafted', 'work_order_approved', 'work_order_rejected'
                )),
            actor TEXT NOT NULL
                CONSTRAINT ck_incident_events_actor CHECK (actor IN ('system', 'dispatcher')),
            reverses_event_id UUID,
            evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX idx_incident_events_incident_id ON incident_events (incident_id, created_at)"
    )

    op.execute(
        """
        CREATE TABLE incident_reports (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            report_id UUID NOT NULL,
            incident_id UUID NOT NULL,
            added_by_event_id UUID NOT NULL,
            removed_by_event_id UUID,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            deleted_at TIMESTAMPTZ,
            -- A link is removed by exactly one split or undo event, so both are set or neither.
            CONSTRAINT ck_incident_reports_removed_together
                CHECK ((removed_by_event_id IS NULL) = (deleted_at IS NULL))
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX idx_incident_reports_report_id_unique "
        "ON incident_reports (report_id) WHERE deleted_at IS NULL"
    )
    op.execute(
        "CREATE INDEX idx_incident_reports_incident_id_active "
        "ON incident_reports (incident_id) WHERE deleted_at IS NULL"
    )
    op.execute(
        "CREATE INDEX idx_incident_reports_deleted ON incident_reports (deleted_at) "
        "WHERE deleted_at IS NOT NULL"
    )

    op.execute(
        """
        CREATE TABLE merge_blocks (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            report_a_id UUID NOT NULL,
            report_b_id UUID NOT NULL,
            created_by_event_id UUID NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            deleted_at TIMESTAMPTZ,
            CONSTRAINT ck_merge_blocks_ordered_pair CHECK (report_a_id < report_b_id)
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX idx_merge_blocks_pair_unique "
        "ON merge_blocks (report_a_id, report_b_id) WHERE deleted_at IS NULL"
    )
    op.execute(
        "CREATE INDEX idx_merge_blocks_deleted ON merge_blocks (deleted_at) "
        "WHERE deleted_at IS NOT NULL"
    )

    for table in TABLES_WITH_UPDATED_AT:
        op.execute(
            f"CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION update_updated_at()"
        )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS merge_blocks")
    op.execute("DROP TABLE IF EXISTS incident_reports")
    op.execute("DROP TABLE IF EXISTS incident_events")
    op.execute("DROP TABLE IF EXISTS incidents")
