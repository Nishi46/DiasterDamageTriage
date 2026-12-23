"""The ORM models match the schema the hand-written migrations build.

Migrations are written by hand (autogenerate can't express the partial indexes,
HNSW index, trigger or view), so these tests keep the models honest. Alembic's
compare_metadata covers tables, columns, types, server defaults and index columns.
It ignores CHECK constraints and partial-index WHERE clauses, so the last two tests
compare those through Postgres's own deparsed text. Triggers and the view are
checked in the schema tests, not here.
"""

from typing import Any, Literal

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, Engine, inspect, text

import app.models  # noqa: F401  (registers every table on Base.metadata)
from app.db.base import Base

# Objects in the database that the ORM deliberately doesn't model, each with its reason.
EXPECTED_UNMODELLED_TABLES = {
    # Created by the postgis extension itself; it holds SRID definitions, not app data.
    "spatial_ref_sys": "owned by the PostGIS extension",
}

NameKind = Literal[
    "schema",
    "table",
    "column",
    "index",
    "unique_constraint",
    "foreign_key_constraint",
]


def _include_name(name: str | None, type_: NameKind, parent_names: Any) -> bool:
    return not (type_ == "table" and name in EXPECTED_UNMODELLED_TABLES)


def test_models_match_migrated_schema(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as conn:
        context = MigrationContext.configure(
            conn,
            opts={
                "compare_type": True,
                "compare_server_default": True,
                "include_name": _include_name,
            },
        )
        diff = compare_metadata(context, Base.metadata)

    assert diff == [], f"ORM models and migrations disagree: {diff}"


def test_expected_exceptions_still_exist(migrated_engine: Engine) -> None:
    """An exception that no longer applies should be removed from the list, not kept silently."""
    existing = set(inspect(migrated_engine).get_table_names())

    assert set(EXPECTED_UNMODELLED_TABLES) <= existing


def test_check_constraint_names_match(migrated_engine: Engine) -> None:
    """compare_metadata ignores CHECK constraints, so compare their names per table here."""
    modelled = {
        (table.name, constraint.name)
        for table in Base.metadata.tables.values()
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    with migrated_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT rel.relname, con.conname FROM pg_constraint con "
                "JOIN pg_class rel ON rel.oid = con.conrelid "
                "JOIN pg_namespace ns ON ns.oid = rel.relnamespace "
                "WHERE con.contype = 'c' AND ns.nspname = 'public' AND rel.relname = ANY(:tables)"
            ),
            {"tables": list(Base.metadata.tables)},
        )
        migrated = {(table, name) for table, name in rows}

    assert modelled == migrated


def _deparsed(conn: Any, table: str) -> dict[str, str]:
    """CHECK definitions and partial-index predicates of `table`, as Postgres prints them."""
    rows = conn.execute(
        text(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = CAST(:t AS regclass) AND contype = 'c' "
            "UNION ALL "
            "SELECT c.relname, pg_get_expr(i.indpred, i.indrelid) FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indexrelid "
            "WHERE i.indrelid = CAST(:t AS regclass) AND i.indpred IS NOT NULL"
        ),
        {"t": table},
    )
    return {name.removeprefix("model_"): definition for name, definition in rows}


def test_check_expressions_and_index_predicates_match(migrated_engine: Engine) -> None:
    """Rebuild each model's CHECKs and partial indexes on a temp copy, so Postgres
    normalises both sides the same way, then compare the text."""
    with migrated_engine.connect() as conn, conn.begin() as transaction:
        for table in Base.metadata.sorted_tables:
            copy = f"model_{table.name}"
            conn.execute(text(f'CREATE TEMP TABLE "{copy}" (LIKE "{table.name}")'))
            for constraint in table.constraints:
                if isinstance(constraint, CheckConstraint):
                    conn.execute(
                        text(
                            f'ALTER TABLE "{copy}" ADD CONSTRAINT "model_{constraint.name}" '
                            f"CHECK ({constraint.sqltext})"
                        )
                    )
            for index in table.indexes:
                where = index.dialect_options["postgresql"]["where"]
                if where is not None:
                    # Only the predicate is compared; compare_metadata checks the key columns.
                    conn.execute(
                        text(f'CREATE INDEX "model_{index.name}" ON "{copy}" (id) WHERE {where}')
                    )
            assert _deparsed(conn, copy) == _deparsed(conn, table.name), table.name
        transaction.rollback()
