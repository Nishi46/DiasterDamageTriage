import importlib.util
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, text

from app.db.extensions import REQUIRED_EXTENSIONS
from app.db.maintenance import alembic_config
from app.db.session import make_engine


def _scalars(engine: Engine, sql: str) -> list[str]:
    with engine.connect() as conn:
        return list(conn.execute(text(sql)).scalars())


def test_required_extensions_are_installed(migrated_engine: Engine) -> None:
    installed = _scalars(migrated_engine, "SELECT extname FROM pg_extension")
    assert set(REQUIRED_EXTENSIONS) <= set(installed)


def test_update_updated_at_function_exists(migrated_engine: Engine) -> None:
    functions = _scalars(migrated_engine, "SELECT proname FROM pg_proc")
    assert "update_updated_at" in functions


def test_upgrade_twice_is_harmless(scratch_database_url: str) -> None:
    config = alembic_config(scratch_database_url)
    command.upgrade(config, "head")
    command.upgrade(config, "head")

    engine = make_engine(scratch_database_url)
    try:
        versions = _scalars(engine, "SELECT version_num FROM alembic_version")
    finally:
        engine.dispose()
    assert len(versions) == 1


def test_upgrade_on_database_that_already_has_the_extensions(scratch_database_url: str) -> None:
    engine = make_engine(scratch_database_url)
    try:
        with engine.begin() as conn:
            for name in REQUIRED_EXTENSIONS:
                conn.execute(text(f'CREATE EXTENSION IF NOT EXISTS "{name}"'))
    finally:
        engine.dispose()

    command.upgrade(alembic_config(scratch_database_url), "0001")

    engine = make_engine(scratch_database_url)
    try:
        assert set(_scalars(engine, "SELECT version_num FROM alembic_version")) == {"0001"}
    finally:
        engine.dispose()


def test_migration_0001_refuses_a_server_without_an_extension(scratch_database_url: str) -> None:
    config = alembic_config(scratch_database_url)
    # 0001 reads this override so the test can name an extension no server has.
    config.attributes["required_extensions"] = ("vector", "not_a_real_extension")

    with pytest.raises(RuntimeError, match="not_a_real_extension") as excinfo:
        command.upgrade(config, "0001")

    # Only the unavailable one is named, not every required extension.
    assert "on this server: not_a_real_extension." in str(excinfo.value)
    assert "db/Dockerfile" in str(excinfo.value)
    engine = make_engine(scratch_database_url)
    try:
        version_table = _scalars(engine, "SELECT to_regclass('alembic_version')::text")
        if version_table != [None]:
            assert _scalars(engine, "SELECT version_num FROM alembic_version") == []
        assert _scalars(engine, "SELECT extname FROM pg_extension WHERE extname = 'vector'") == []
    finally:
        engine.dispose()


def test_migration_extension_list_matches_the_health_check() -> None:
    # 0001 keeps its own copy (migrations never import from app), so guard against drift.
    path = Path(__file__).parents[1] / "migrations/versions/0001_extensions_and_trigger.py"
    spec = importlib.util.spec_from_file_location("migration_0001", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.EXTENSIONS == REQUIRED_EXTENSIONS


EXPECTED_TABLES = {
    "reports",
    "report_extractions",
    "incidents",
    "incident_events",
    "incident_reports",
    "merge_blocks",
    "queue_jobs",
    "system_flags",
    "work_orders",
    "work_order_llm_calls",
}


def _schema_snapshot(database_url: str) -> dict[str, set[str]]:
    engine = make_engine(database_url)
    try:
        return {
            "tables": set(
                _scalars(
                    engine,
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                    "AND tablename NOT IN ('alembic_version', 'spatial_ref_sys')",
                )
            ),
            "views": set(
                _scalars(
                    engine,
                    "SELECT viewname FROM pg_views WHERE schemaname = 'public' "
                    "AND viewname NOT IN ('geography_columns', 'geometry_columns')",
                )
            ),
            "extensions": set(
                _scalars(engine, "SELECT extname FROM pg_extension WHERE extname <> 'plpgsql'")
            ),
            "functions": set(
                _scalars(
                    engine,
                    "SELECT proname FROM pg_proc WHERE proname = 'update_updated_at'",
                )
            ),
            "versions": set(_scalars(engine, "SELECT version_num FROM alembic_version")),
        }
    finally:
        engine.dispose()


def test_round_trip_upgrade_downgrade_upgrade(scratch_database_url: str) -> None:
    config = alembic_config(scratch_database_url)

    command.upgrade(config, "head")
    after_upgrade = _schema_snapshot(scratch_database_url)
    assert after_upgrade["tables"] == EXPECTED_TABLES
    assert after_upgrade["views"] == {"report_effective_locations"}
    assert after_upgrade["extensions"] == set(REQUIRED_EXTENSIONS)
    assert after_upgrade["functions"] == {"update_updated_at"}
    assert after_upgrade["versions"] == {"0009"}

    command.downgrade(config, "base")
    assert _schema_snapshot(scratch_database_url) == {
        "tables": set(),
        "views": set(),
        "extensions": set(),
        "functions": set(),
        "versions": set(),
    }

    command.upgrade(config, "head")
    assert _schema_snapshot(scratch_database_url) == after_upgrade


def _closed_reason_checks(database_url: str) -> set[str]:
    engine = make_engine(database_url)
    try:
        return set(
            _scalars(
                engine,
                "SELECT conname FROM pg_constraint "
                "WHERE conrelid = 'incidents'::regclass AND conname LIKE 'ck_incidents_closed%'",
            )
        )
    finally:
        engine.dispose()


def test_0008_backfills_and_clears_closed_reason_and_downgrade_drops_the_checks(
    scratch_database_url: str,
) -> None:
    config = alembic_config(scratch_database_url)
    command.upgrade(config, "0007")
    engine = make_engine(scratch_database_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO incidents (status) VALUES ('closed')"))
            conn.execute(
                text("INSERT INTO incidents (status, closed_reason) VALUES ('open', 'duplicate')")
            )
        command.upgrade(config, "0008")
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT status, closed_reason FROM incidents")).all()
            reasons: dict[str, str | None] = {status: reason for status, reason in rows}
    finally:
        engine.dispose()

    assert reasons == {"closed": "resolved", "open": None}
    assert _closed_reason_checks(scratch_database_url) == {
        "ck_incidents_closed_reason",
        "ck_incidents_closed_reason_value",
    }
    command.downgrade(config, "0007")
    assert _closed_reason_checks(scratch_database_url) == set()
