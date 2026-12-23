"""Extensions and the shared updated_at trigger function.

Revision ID: 0001
Revises:
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Copied, not imported: a migration must not change when app code does.
# app.db.extensions.REQUIRED_EXTENSIONS lists the same names for the health check.
EXTENSIONS = ("uuid-ossp", "postgis", "vector")


def _extensions() -> tuple[str, ...]:
    # Tests set config.attributes["required_extensions"] to name an unavailable extension.
    override = op.get_context().config.attributes.get("required_extensions")
    return tuple(override) if override is not None else EXTENSIONS


def _ensure_available(names: Sequence[str]) -> None:
    available = set(
        op.get_bind()
        .execute(
            text("SELECT name FROM pg_available_extensions WHERE name = ANY(:names)"),
            {"names": list(names)},
        )
        .scalars()
    )
    missing = [name for name in names if name not in available]
    if missing:
        raise RuntimeError(
            "Postgres extension(s) not available on this server: "
            f"{', '.join(missing)}. Use the image built from db/Dockerfile "
            "(Postgres 16 with PostGIS and pgvector), or install the missing packages."
        )


def upgrade() -> None:
    extensions = _extensions()
    _ensure_available(extensions)
    for name in extensions:
        op.execute(f'CREATE EXTENSION IF NOT EXISTS "{name}"')

    op.execute(
        """
        CREATE OR REPLACE FUNCTION update_updated_at() RETURNS trigger AS $$
        BEGIN
            NEW.updated_at = now();
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS update_updated_at()")
    for name in reversed(_extensions()):
        op.execute(f'DROP EXTENSION IF EXISTS "{name}"')
