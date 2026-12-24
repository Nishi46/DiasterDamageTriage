"""app.db.maintenance: the database helpers the tests, evals and storm runs share."""

import uuid
from collections.abc import Callable, Iterator

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, make_url, text

from app.db.maintenance import (
    UnsafeDatabaseNameError,
    UnsafeEvalDatabaseError,
    alembic_config,
    check_eval_database_url,
    create_database,
    drop_database,
    migrate_head,
    truncate_all,
)
from app.db.session import make_engine

SERVER = "postgresql+psycopg://triage:triage@localhost:5435"
APP_URL = f"{SERVER}/triage"
TEST_URL = f"{SERVER}/triage_test"
RECORD_URL = f"{SERVER}/triage_record_eval"


def _check(
    url: str,
    *,
    database_url: str = APP_URL,
    test_database_url: str = TEST_URL,
    record_database_url: str | None = RECORD_URL,
) -> None:
    check_eval_database_url(
        url,
        database_url=database_url,
        test_database_url=test_database_url,
        record_database_url=record_database_url,
    )


def test_the_guard_accepts_an_eval_database() -> None:
    _check(f"{SERVER}/triage_eval")
    _check(f"{SERVER}/triage_storm_eval")


@pytest.mark.parametrize(
    "name", ["triage", "triage_test", "triage_evaluation", "eval", "", "_eval"]
)
def test_the_guard_refuses_a_name_not_ending_in_eval(name: str) -> None:
    with pytest.raises(UnsafeEvalDatabaseError, match="_eval"):
        _check(f"{SERVER}/{name}")


def test_the_guard_refuses_the_app_database() -> None:
    same = f"{SERVER}/dev_eval"
    with pytest.raises(UnsafeEvalDatabaseError, match="DATABASE_URL"):
        _check(same, database_url=same)


def test_the_guard_refuses_the_test_database() -> None:
    same = f"{SERVER}/odd_eval"
    with pytest.raises(UnsafeEvalDatabaseError, match="TEST_DATABASE_URL"):
        _check(same, test_database_url=same)


def test_the_guard_refuses_the_recorders_database() -> None:
    # The recorder's database is the budget ledger: run, tune and the storm drop theirs.
    with pytest.raises(UnsafeEvalDatabaseError, match="RECORD_DATABASE_URL"):
        _check(
            "postgresql+psycopg://other:pw@127.0.0.1:5435/triage_record_eval",
            record_database_url=RECORD_URL,
        )


def test_the_recorder_checks_its_own_database_without_a_record_url() -> None:
    _check(RECORD_URL, record_database_url=None)


def test_the_guard_compares_database_names_not_whole_urls() -> None:
    with pytest.raises(UnsafeEvalDatabaseError, match="DATABASE_URL"):
        _check(
            "postgresql+psycopg://other:pw@127.0.0.1:5435/dev_eval",
            database_url=f"{SERVER}/dev_eval",
        )


@pytest.mark.parametrize("name", ['bad"name_eval', "Upper_eval", "semi;colon_eval"])
def test_the_guard_refuses_a_name_that_is_not_a_plain_identifier(name: str) -> None:
    with pytest.raises(UnsafeEvalDatabaseError, match="letters"):
        _check(f"{SERVER}/{name}")


@pytest.mark.parametrize("helper", [create_database, drop_database])
@pytest.mark.parametrize(
    ("name", "suffix"),
    [
        ("triage", "_eval"),
        ("triage", "_test"),
        ("triage_test", "_eval"),
        ("triage_eval", "_test"),
        ("_eval", "_eval"),
        ("_test", "_test"),
        ('bad"name_eval', "_eval"),
        ("Upper_test", "_test"),
        ("postgres", "_eval"),
        ("triage_dev", ""),
        ("triage_dev", "_dev"),
    ],
)
def test_create_and_drop_refuse_a_name_before_connecting(
    helper: Callable[..., None], name: str, suffix: str
) -> None:
    # An unreachable server: a refused name must never get as far as a connection.
    url = f"postgresql+psycopg://triage:triage@127.0.0.1:1/{name}"
    with pytest.raises(UnsafeDatabaseNameError):
        helper(url, allowed_suffix=suffix)


@pytest.fixture
def scratch_eval_url(test_database_url: str) -> Iterator[str]:
    url = make_url(test_database_url)
    name = f"{url.database}_maint_{uuid.uuid4().hex[:8]}_eval"
    scratch = url.set(database=name).render_as_string(hide_password=False)
    yield scratch
    drop_database(scratch, allowed_suffix="_eval")


def _database_exists(url: str) -> bool:
    name = make_url(url).database
    engine = make_engine(make_url(url).set(database="postgres").render_as_string(False))
    try:
        with engine.connect() as conn:
            found = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}
            ).scalar()
    finally:
        engine.dispose()
    return found is not None


def _head_revision(url: str) -> str | None:
    return ScriptDirectory.from_config(alembic_config(url)).get_current_head()


def _scalars(engine: Engine, sql: str) -> list[object]:
    with engine.connect() as conn:
        return list(conn.execute(text(sql)).scalars())


def test_create_migrate_and_drop_a_scratch_eval_database(
    scratch_eval_url: str, test_database_url: str
) -> None:
    _check(scratch_eval_url, test_database_url=test_database_url)

    create_database(scratch_eval_url, allowed_suffix="_eval")
    create_database(scratch_eval_url, allowed_suffix="_eval")  # a second create is a no-op
    migrate_head(scratch_eval_url)

    engine = make_engine(scratch_eval_url)
    try:
        assert _scalars(engine, "SELECT version_num FROM alembic_version") == [
            _head_revision(scratch_eval_url)
        ]
    finally:
        engine.dispose()

    drop_database(scratch_eval_url, allowed_suffix="_eval")
    assert not _database_exists(scratch_eval_url)


def test_truncate_all_empties_tables_but_keeps_the_migration_state(
    scratch_eval_url: str,
) -> None:
    create_database(scratch_eval_url, allowed_suffix="_eval")
    migrate_head(scratch_eval_url)
    engine = make_engine(scratch_eval_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO system_flags (key, value) VALUES ('k', '{}'::jsonb)"))
        truncate_all(engine)

        assert _scalars(engine, "SELECT count(*) FROM system_flags") == [0]
        assert len(_scalars(engine, "SELECT version_num FROM alembic_version")) == 1
        assert _scalars(engine, "SELECT count(*) FROM spatial_ref_sys")[0] != 0
    finally:
        engine.dispose()
