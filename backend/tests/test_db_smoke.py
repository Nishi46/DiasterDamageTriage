import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

SECRET_PARAMETER = "resident-secret-4f1c9a"


def test_session_connects(session: Session) -> None:
    assert session.execute(text("SELECT 1")).scalar_one() == 1


def test_session_uses_utc(session: Session) -> None:
    assert session.execute(text("SHOW timezone")).scalar_one() == "UTC"


def test_failing_statement_hides_bound_parameters(db_engine: Engine) -> None:
    # The table doesn't exist, so Postgres's own message never echoes the value;
    # anything that leaks it would come from SQLAlchemy's "[parameters: ...]" suffix.
    with db_engine.connect() as conn, pytest.raises(DBAPIError) as excinfo:
        conn.execute(
            text("SELECT :value FROM table_that_does_not_exist"), {"value": SECRET_PARAMETER}
        )

    assert SECRET_PARAMETER not in str(excinfo.value)
