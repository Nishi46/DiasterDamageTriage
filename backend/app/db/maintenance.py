"""Whole-database chores shared by the tests, the eval runs and the storm runs.

Each of these destroys data, so callers guard the URL first: the tests with conftest's
`check_test_database_url`, the eval and storm commands with `check_eval_database_url`.
`create_database` and `drop_database` also check the name themselves: it must end in the
`allowed_suffix` the caller names (`_eval` or `_test`) and be a plain identifier.
"""

import re
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, make_url, text

from app.db.session import make_engine

BACKEND_DIR = Path(__file__).resolve().parents[2]
EVAL_DATABASE_SUFFIX = "_eval"
TEST_DATABASE_SUFFIX = "_test"
# The only kinds of database these helpers may create or drop.
ALLOWED_SUFFIXES = frozenset({EVAL_DATABASE_SUFFIX, TEST_DATABASE_SUFFIX})
# Database names go into CREATE/DROP DATABASE, which can't take bound parameters.
_PLAIN_IDENTIFIER = re.compile(r"[a-z0-9_]+")
# Kept by truncate_all: the migration state, and PostGIS's reference data.
PRESERVED_TABLES = frozenset({"alembic_version", "spatial_ref_sys"})


class UnsafeEvalDatabaseError(RuntimeError):
    """An eval or storm database URL that could point at data someone wants to keep."""


class UnsafeDatabaseNameError(RuntimeError):
    """A name `create_database` or `drop_database` refuses to touch."""


def _database_name(database_url: str) -> str:
    return make_url(database_url).database or ""


def check_eval_database_url(
    url: str,
    *,
    database_url: str,
    test_database_url: str,
    record_database_url: str | None,
) -> None:
    """Refuse a database an eval or storm run could wipe by mistake.

    The name must end in `_eval` (the test guard needs `_test`, so the two never meet) and
    differ from the app's and the tests' database names. Run, tune and the storm drop their
    database, so they pass `record_database_url` too: the recorder's database is the daily
    budget's ledger. The recorder checks its own URL and passes None.
    """
    name = _database_name(url)
    if not name.endswith(EVAL_DATABASE_SUFFIX) or name == EVAL_DATABASE_SUFFIX:
        raise UnsafeEvalDatabaseError(
            f"Database {name!r} can't be used for an eval run: its name must end in "
            f"{EVAL_DATABASE_SUFFIX!r} because the run drops and re-creates it."
        )
    if not _PLAIN_IDENTIFIER.fullmatch(name):
        raise UnsafeEvalDatabaseError(
            f"Database {name!r} can't be used for an eval run: use only lowercase letters, "
            "digits and underscores."
        )
    if name == _database_name(database_url):
        raise UnsafeEvalDatabaseError(
            f"The eval database and DATABASE_URL both name {name!r}; they must differ."
        )
    if name == _database_name(test_database_url):
        raise UnsafeEvalDatabaseError(
            f"The eval database and TEST_DATABASE_URL both name {name!r}; they must differ."
        )
    if record_database_url is not None and name == _database_name(record_database_url):
        raise UnsafeEvalDatabaseError(
            f"The eval database and RECORD_DATABASE_URL both name {name!r}; they must differ, "
            "because this run drops its database and the recorder's holds the call budget."
        )


def _checked_name(database_url: str, allowed_suffix: str) -> str:
    """The database name, if it is one these helpers may create or drop."""
    if allowed_suffix not in ALLOWED_SUFFIXES:
        raise UnsafeDatabaseNameError(
            f"allowed_suffix must be one of {sorted(ALLOWED_SUFFIXES)}, not {allowed_suffix!r}"
        )
    name = _database_name(database_url)
    if not name.endswith(allowed_suffix) or name == allowed_suffix:
        raise UnsafeDatabaseNameError(
            f"Refusing to create or drop database {name!r}: its name must end in "
            f"{allowed_suffix!r}."
        )
    if not _PLAIN_IDENTIFIER.fullmatch(name):
        raise UnsafeDatabaseNameError(
            f"Refusing to create or drop database {name!r}: use only lowercase letters, "
            "digits and underscores."
        )
    return name


def alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    config.attributes["configure_logger"] = False
    return config


def migrate_head(database_url: str) -> None:
    command.upgrade(alembic_config(database_url), "head")


def _maintenance_engine(database_url: str) -> Engine:
    url = make_url(database_url).set(database="postgres")
    return make_engine(url.render_as_string(hide_password=False)).execution_options(
        isolation_level="AUTOCOMMIT"
    )


def create_database(database_url: str, *, allowed_suffix: str) -> None:
    name = _checked_name(database_url, allowed_suffix)
    engine = _maintenance_engine(database_url)
    try:
        with engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}
            ).scalar()
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{name}"'))
    finally:
        engine.dispose()


def drop_database(database_url: str, *, allowed_suffix: str) -> None:
    name = _checked_name(database_url, allowed_suffix)
    engine = _maintenance_engine(database_url)
    try:
        with engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        engine.dispose()


def truncate_all(engine: Engine) -> None:
    with engine.begin() as conn:
        tables = [
            name
            for name in conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            ).scalars()
            if name not in PRESERVED_TABLES
        ]
        if tables:
            joined = ", ".join(f'"{name}"' for name in tables)
            conn.execute(text(f"TRUNCATE {joined} RESTART IDENTITY"))
