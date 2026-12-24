import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.system_flags import SystemFlag


def _insert(session: Session, row: object) -> None:
    session.add(row)
    session.flush()


def test_flag_gets_defaults(session: Session) -> None:
    flag = SystemFlag(key="extraction_pause")
    _insert(session, flag)
    session.refresh(flag)

    assert flag.id is not None
    assert flag.value == {}
    assert flag.created_at is not None
    assert flag.updated_at is not None


def test_duplicate_key_is_rejected(session: Session) -> None:
    _insert(session, SystemFlag(key="extraction_pause"))

    with pytest.raises(IntegrityError, match="idx_system_flags_key_unique"):
        _insert(session, SystemFlag(key="extraction_pause"))


def test_updated_at_trigger_fires_on_system_flags(session: Session) -> None:
    flag = SystemFlag(key="extraction_pause")
    _insert(session, flag)
    session.commit()
    session.refresh(flag)
    before = flag.updated_at

    flag.value = {"reason": "daily_budget"}
    session.commit()
    session.refresh(flag)

    assert flag.updated_at > before
