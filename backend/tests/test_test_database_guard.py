import pytest

from tests.conftest import UnsafeTestDatabaseError, check_test_database_url

APP_URL = "postgresql+psycopg://triage:triage@localhost:5435/triage"


def test_default_test_database_is_accepted() -> None:
    check_test_database_url(
        "postgresql+psycopg://triage:triage@localhost:5435/triage_test", APP_URL
    )


def test_name_without_test_suffix_is_refused() -> None:
    with pytest.raises(UnsafeTestDatabaseError, match="_test"):
        check_test_database_url(APP_URL.replace("/triage", "/triage_scratch"), APP_URL)


def test_test_database_that_is_the_app_database_is_refused() -> None:
    same = "postgresql+psycopg://triage:triage@localhost:5435/triage_test"

    with pytest.raises(UnsafeTestDatabaseError, match="DATABASE_URL"):
        check_test_database_url(same, same)
