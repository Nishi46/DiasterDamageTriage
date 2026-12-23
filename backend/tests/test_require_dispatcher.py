from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.api.deps import SESSION_COOKIE_NAME, get_auth_manager, require_dispatcher
from app.api.errors import install_error_handlers
from app.domain.auth import DispatcherSession
from app.managers.auth_manager import DISPATCHER_LOGIN_BUCKET, AuthManager
from app.rate_limit import RateLimiter
from app.security.session_token import SessionTokens

SECRET = "q" * 32
TTL = timedelta(hours=12)
NOW = datetime(2026, 12, 22, 14, 0, tzinfo=UTC)
UNAUTHENTICATED = {
    "error": {
        "code": "UNAUTHENTICATED",
        "message": "Sign in to continue.",
        "status": 401,
        "details": [],
    }
}


@pytest.fixture
def tokens() -> SessionTokens:
    return SessionTokens(secret=SECRET, ttl=TTL)


@pytest.fixture
def client(tokens: SessionTokens) -> TestClient:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/guarded")
    def guarded(
        session: Annotated[DispatcherSession, Depends(require_dispatcher)],
    ) -> dict[str, str]:
        return {"display_name": session.display_name}

    manager = AuthManager(
        password="pw",
        tokens=tokens,
        limiter=RateLimiter({DISPATCHER_LOGIN_BUCKET: 5}),
        clock=lambda: NOW,
    )
    app.dependency_overrides[get_auth_manager] = lambda: manager
    return TestClient(app)


def test_no_cookie_is_401_in_the_contract_shape(client: TestClient) -> None:
    response = client.get("/guarded")

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert response.json() == UNAUTHENTICATED


def test_garbage_cookie_is_401(client: TestClient) -> None:
    client.cookies.set(SESSION_COOKIE_NAME, "garbage")

    response = client.get("/guarded")

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert response.json() == UNAUTHENTICATED


def test_expired_cookie_is_401(client: TestClient, tokens: SessionTokens) -> None:
    client.cookies.set(SESSION_COOKIE_NAME, tokens.sign("Sam", NOW - TTL - timedelta(seconds=1)))

    response = client.get("/guarded")

    assert response.status_code == HTTPStatus.UNAUTHORIZED


def test_valid_cookie_passes_the_session_through(client: TestClient, tokens: SessionTokens) -> None:
    client.cookies.set(SESSION_COOKIE_NAME, tokens.sign("Sam", NOW))

    response = client.get("/guarded")

    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"display_name": "Sam"}
