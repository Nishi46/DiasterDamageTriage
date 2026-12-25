"""`GET /api/v1/report/photo`: a report's photo bytes, behind dispatcher login."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import SESSION_COOKIE_NAME
from app.api.schemas.incident_detail import REPORT_PHOTO_PATH
from app.config import Settings, get_settings
from app.db.session import get_session
from app.media.local import LocalMediaStore
from app.security.session_token import SessionTokens
from tests.factories import make_report

SECRET = "p" * 32
KEY = "reports/abc/photo.jpg"
MAX_AGE_S = 120


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        dispatcher_password=SecretStr("pw"),
        session_secret=SecretStr(SECRET),
        media_local_dir=tmp_path,
        report_photo_cache_max_age_s=MAX_AGE_S,
    )


@pytest.fixture
def client(session_factory: sessionmaker[Session], settings: Settings) -> TestClient:
    from app.main import create_app

    app = create_app(settings)

    def override_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)
    tokens = SessionTokens(secret=SECRET, ttl=timedelta(hours=12))
    client.cookies.set(SESSION_COOKIE_NAME, tokens.sign("Sam", datetime.now(UTC)))
    return client


def _report(session: Session, photo_key: str | None) -> uuid.UUID:
    report = make_report(photo_key=photo_key)
    session.add(report)
    session.commit()
    return report.id


def test_photo_bytes_and_headers(client: TestClient, session: Session, settings: Settings) -> None:
    LocalMediaStore(root=settings.media_local_dir, public_base_url="/media").put(
        KEY, b"jpeg-bytes", "image/jpeg"
    )
    report_id = _report(session, KEY)

    response = client.get(REPORT_PHOTO_PATH, params={"report_id": str(report_id)})

    assert response.status_code == HTTPStatus.OK
    assert response.content == b"jpeg-bytes"
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["cache-control"] == f"private, max-age={MAX_AGE_S}"
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("photo_key", [None, KEY], ids=["no_photo", "file_gone"])
def test_missing_photo_is_404(client: TestClient, session: Session, photo_key: str | None) -> None:
    report_id = _report(session, photo_key)

    response = client.get(REPORT_PHOTO_PATH, params={"report_id": str(report_id)})

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.json()["error"]["code"] == "PHOTO_NOT_FOUND"


def test_unknown_report_is_404(client: TestClient) -> None:
    response = client.get(REPORT_PHOTO_PATH, params={"report_id": str(uuid.uuid4())})

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.json()["error"]["code"] == "PHOTO_NOT_FOUND"


def test_bad_id_is_422(client: TestClient) -> None:
    response = client.get(REPORT_PHOTO_PATH, params={"report_id": "nope"})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_no_cookie_is_401(client: TestClient, session: Session) -> None:
    client.cookies.clear()

    response = client.get(REPORT_PHOTO_PATH, params={"report_id": str(_report(session, KEY))})

    assert response.status_code == HTTPStatus.UNAUTHORIZED
