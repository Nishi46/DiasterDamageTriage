from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import SESSION_COOKIE_NAME
from app.config import Settings, get_settings
from app.db.session import get_session
from app.main import create_app
from app.priority.rules import DEFAULT_RULES_PATH, PriorityRulesError
from app.security.session_token import SessionTokens
from tests.factories import seed_incident

SECRET = "p" * 32


def _settings(rules_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        dispatcher_password=SecretStr("pw"),
        session_secret=SecretStr(SECRET),
        priority_rules_path=rules_path,
    )


def _rules_file(tmp_path: Path, **changes: object) -> Path:
    data = yaml.safe_load(DEFAULT_RULES_PATH.read_text())
    data.update(changes)
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


def test_bad_rules_stop_create_app(tmp_path: Path) -> None:
    path = _rules_file(tmp_path, max_score=150)

    with pytest.raises(PriorityRulesError, match="max_score"):
        create_app(_settings(path))


def test_missing_rules_file_stops_create_app(tmp_path: Path) -> None:
    with pytest.raises(PriorityRulesError):
        create_app(_settings(tmp_path / "missing.yaml"))


def test_create_app_keeps_the_rules(tmp_path: Path) -> None:
    app = create_app(_settings(_rules_file(tmp_path, version="v9")))

    assert app.state.priority_rules.version == "v9"


@pytest.fixture
def client_with_max_50(
    tmp_path: Path, session_factory: sessionmaker[Session]
) -> Iterator[TestClient]:
    settings = _settings(_rules_file(tmp_path, max_score=50))
    app = create_app(settings)

    def override_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)
    tokens = SessionTokens(secret=SECRET, ttl=timedelta(hours=12))
    client.cookies.set(SESSION_COOKIE_NAME, tokens.sign("Sam", datetime.now(UTC)))
    yield client


def test_priority_capped_uses_the_rules_max_score(
    client_with_max_50: TestClient, session: Session
) -> None:
    reasons = [
        {"code": "LIVE_WIRE", "label": "Live wire reported", "points": 40},
        {"code": "TYPE_DOWNED_LINE", "label": "Downed line or pole", "points": 20},
    ]
    seed_incident(session, priority=50, reasons=reasons)
    session.commit()

    response = client_with_max_50.post("/api/v1/incidents/list", json={})

    (item,) = response.json()["items"]
    assert item["priority_capped"] is True
