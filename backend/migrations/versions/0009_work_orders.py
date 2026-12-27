"""work_orders and work_order_llm_calls (Feature 8).

`work_orders` holds drafted, approved and rejected orders; one active draft per incident.
`work_order_llm_calls` is append-only and counts each Gemini call a draft or refresh makes,
so the shared daily budget sees them next to `report_extractions.gemini_calls`.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-24
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Copied from app/domain/enums.py: migrations never import from `app`.
WORK_ORDER_STATUSES = ("draft", "approved", "rejected")
DESCRIPTION_SOURCES = ("llm", "template")
LLM_CALL_OUTCOMES = ("succeeded", "model_error", "invalid_output")
DAMAGE_TYPES = ("fallen_tree", "flooding", "road_damage", "downed_line")

TABLES = ("work_orders", "work_order_llm_calls")


def _values(values: Sequence[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE work_orders (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            incident_id UUID NOT NULL,
            incident_version INTEGER NOT NULL,
            incident_report_count INTEGER NOT NULL,
            status TEXT NOT NULL
                CONSTRAINT ck_work_orders_status
                CHECK (status IN ({_values(WORK_ORDER_STATUSES)})),
            version INTEGER NOT NULL DEFAULT 0,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            description_source TEXT NOT NULL
                CONSTRAINT ck_work_orders_description_source
                CHECK (description_source IN ({_values(DESCRIPTION_SOURCES)})),
            description_model TEXT,
            prompt_version TEXT,
            damage_type TEXT
                CONSTRAINT ck_work_orders_damage_type
                CHECK (damage_type IS NULL OR damage_type IN ({_values(DAMAGE_TYPES)})),
            priority INTEGER,
            priority_reasons JSONB NOT NULL DEFAULT '[]'::jsonb,
            hazards JSONB NOT NULL DEFAULT '{{}}'::jsonb,
            location geography(Point, 4326),
            radius_m DOUBLE PRECISION,
            location_note TEXT,
            crew_type TEXT NOT NULL,
            equipment JSONB NOT NULL DEFAULT '[]'::jsonb,
            safety_notes JSONB NOT NULL DEFAULT '[]'::jsonb,
            dispatcher_notes TEXT,
            edited_fields JSONB NOT NULL DEFAULT '[]'::jsonb,
            decided_by TEXT,
            decided_at TIMESTAMPTZ,
            rejection_reason TEXT,
            drafted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            deleted_at TIMESTAMPTZ,
            CONSTRAINT ck_work_orders_llm_fields CHECK (
                (description_source = 'llm')
                = (description_model IS NOT NULL AND prompt_version IS NOT NULL)
            ),
            CONSTRAINT ck_work_orders_decision CHECK (
                (status = 'draft' AND decided_by IS NULL AND decided_at IS NULL)
                OR (status <> 'draft' AND decided_by IS NOT NULL AND decided_at IS NOT NULL)
            ),
            CONSTRAINT ck_work_orders_rejection_reason
                CHECK ((status = 'rejected') = (rejection_reason IS NOT NULL)),
            CONSTRAINT ck_work_orders_lists CHECK (
                jsonb_typeof(equipment) = 'array'
                AND jsonb_typeof(safety_notes) = 'array'
                AND jsonb_typeof(edited_fields) = 'array'
                AND jsonb_typeof(priority_reasons) = 'array'
                AND jsonb_typeof(hazards) = 'object'
            )
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX idx_work_orders_incident_id_draft_unique ON work_orders (incident_id) "
        "WHERE status = 'draft' AND deleted_at IS NULL"
    )
    op.execute(
        "CREATE INDEX idx_work_orders_incident_id ON work_orders (incident_id, created_at DESC) "
        "WHERE deleted_at IS NULL"
    )
    op.execute(
        "CREATE INDEX idx_work_orders_status ON work_orders (status, updated_at DESC) "
        "WHERE deleted_at IS NULL"
    )
    op.execute(
        "CREATE INDEX idx_work_orders_deleted ON work_orders (deleted_at) "
        "WHERE deleted_at IS NOT NULL"
    )

    op.execute(
        f"""
        CREATE TABLE work_order_llm_calls (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            incident_id UUID NOT NULL,
            work_order_id UUID,
            model TEXT NOT NULL,
            prompt_version TEXT NOT NULL,
            outcome TEXT NOT NULL
                CONSTRAINT ck_work_order_llm_calls_outcome
                CHECK (outcome IN ({_values(LLM_CALL_OUTCOMES)})),
            gemini_calls INTEGER NOT NULL DEFAULT 1
                CONSTRAINT ck_work_order_llm_calls_gemini_calls CHECK (gemini_calls >= 0),
            error TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            deleted_at TIMESTAMPTZ
        )
        """
    )
    op.execute(
        "CREATE INDEX idx_work_order_llm_calls_created_at ON work_order_llm_calls (created_at) "
        "WHERE gemini_calls > 0"
    )
    op.execute(
        "CREATE INDEX idx_work_order_llm_calls_deleted ON work_order_llm_calls (deleted_at) "
        "WHERE deleted_at IS NOT NULL"
    )

    for table in TABLES:
        op.execute(
            f"CREATE TRIGGER trg_{table}_updated_at BEFORE UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION update_updated_at()"
        )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS work_order_llm_calls")
    op.execute("DROP TABLE IF EXISTS work_orders")
