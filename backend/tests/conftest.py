"""Database fixtures.

The test database comes from TEST_DATABASE_URL (default in app.config.Settings).
It is dropped, re-created and migrated to head once per session. Every table
except alembic_version and PostGIS's spatial_ref_sys is truncated before each
test that asks for `db_engine`, `session` or `session_factory`. Truncation (not
a rolled-back transaction) is used so concurrency tests can see committed rows.

Because truncation is destructive, the run refuses to start unless the test
database's name ends in `_test` and differs from DATABASE_URL's database.
"""

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, make_url, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.session import make_engine, make_session_factory

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_DATABASE_SUFFIX = "_test"
PRESERVED_TABLES = frozenset({"alembic_version", "spatial_ref_sys"})


class UnsafeTestDatabaseError(RuntimeError):
    pass


def check_test_database_url(test_database_url: str, database_url: str) -> None:
    """Refuse a test database the suite could wipe by mistake."""
    test_name = make_url(test_database_url).database or ""
    app_name = make_url(database_url).database or ""
    if not test_name.endswith(TEST_DATABASE_SUFFIX):
        raise UnsafeTestDatabaseError(
            f"TEST_DATABASE_URL points at database {test_name!r}; its name must end in "
            f"{TEST_DATABASE_SUFFIX!r} because the tests truncate every table."
        )
    if test_name == app_name:
        raise UnsafeTestDatabaseError(
            f"TEST_DATABASE_URL and DATABASE_URL both point at database {test_name!r}; "
            "the tests truncate every table, so they must differ."
        )


def pytest_sessionstart(session: pytest.Session) -> None:
    settings = Settings()
    try:
        check_test_database_url(settings.test_database_url, settings.database_url)
    except UnsafeTestDatabaseError as err:
        pytest.exit(f"Refusing to run the tests: {err}", returncode=pytest.ExitCode.USAGE_ERROR)


def alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    config.attributes["configure_logger"] = False
    return config


def _maintenance_engine(database_url: str) -> Engine:
    url = make_url(database_url).set(database="postgres")
    return make_engine(url.render_as_string(hide_password=False)).execution_options(
        isolation_level="AUTOCOMMIT"
    )


def create_database(database_url: str) -> None:
    name = make_url(database_url).database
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


def drop_database(database_url: str) -> None:
    name = make_url(database_url).database
    engine = _maintenance_engine(database_url)
    try:
        with engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def test_database_url() -> str:
    return Settings().test_database_url


@pytest.fixture(scope="session")
def migrated_engine(test_database_url: str) -> Iterator[Engine]:
    # Rebuilt every session: `upgrade head` is a no-op on a database already at head,
    # so an edited migration would otherwise leave a stale schema behind.
    # pytest_sessionstart has already refused any name that isn't a `_test` database.
    drop_database(test_database_url)
    create_database(test_database_url)
    command.upgrade(alembic_config(test_database_url), "head")
    engine = make_engine(test_database_url)
    yield engine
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


@pytest.fixture
def db_engine(migrated_engine: Engine) -> Engine:
    truncate_all(migrated_engine)
    return migrated_engine


@pytest.fixture
def session_factory(db_engine: Engine) -> sessionmaker[Session]:
    return make_session_factory(db_engine)


@pytest.fixture
def session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as session:
        yield session


@pytest.fixture
def scratch_database_url(test_database_url: str) -> Iterator[str]:
    """An empty, unmigrated database that is dropped after the test."""
    url = make_url(test_database_url)
    scratch = url.set(database=f"{url.database}_scratch_{uuid.uuid4().hex[:8]}")
    scratch_url = scratch.render_as_string(hide_password=False)
    create_database(scratch_url)
    yield scratch_url
    drop_database(scratch_url)
