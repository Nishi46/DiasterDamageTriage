from collections.abc import Callable
from http import HTTPStatus

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.deps import SESSION_COOKIE_NAME, get_rate_limiter
from app.config import Settings, get_settings
from app.managers.auth_manager import DISPATCHER_LOGIN_BUCKET
from app.rate_limit import RateLimiter

PASSWORD = "dispatch-test"
SECRET = "t" * 32
LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"
TTL_H = 12


def _settings(**overrides: object) -> Settings:
    fields: dict[str, object] = {
        "dispatcher_password": SecretStr(PASSWORD),
        "session_secret": SecretStr(SECRET),
        "session_ttl_h": TTL_H,
        "login_rate_limit_per_min": 5,
        "cookie_secure": False,
    }
    fields.update(overrides)
    return Settings(_env_file=None, **fields)  # type: ignore[arg-type]


@pytest.fixture
def make_client() -> Callable[..., TestClient]:
    def make(**overrides: object) -> TestClient:
        from app.main import create_app

        app: FastAPI = create_app()
        settings = _settings(**overrides)
        limiter = RateLimiter({DISPATCHER_LOGIN_BUCKET: settings.login_rate_limit_per_min})
        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_rate_limiter] = lambda: limiter
        return TestClient(app)

    return make


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


def test_login_then_me(client: TestClient) -> None:
    response = client.post(LOGIN, json={"password": PASSWORD, "display_name": " Sam "})

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body["display_name"] == "Sam"
    assert body["expires_at"].endswith("Z")
    assert SESSION_COOKIE_NAME in client.cookies

    me = client.get(ME)

    assert me.status_code == HTTPStatus.OK
    assert me.json() == body


def test_cookie_flags(client: TestClient) -> None:
    response = client.post(LOGIN, json={"password": PASSWORD, "display_name": "Sam"})

    cookie = response.headers["set-cookie"]
    parts = {part.strip().split("=")[0].lower() for part in cookie.split(";")}
    assert cookie.startswith(f"{SESSION_COOKIE_NAME}=")
    assert {"httponly", "path", "max-age", "samesite"} <= parts
    assert "samesite=lax" in cookie.lower()
    assert "path=/" in cookie.lower()
    assert f"max-age={TTL_H * 3600}" in cookie.lower()
    assert "secure" not in parts


def test_secure_flag_when_configured(make_client: Callable[..., TestClient]) -> None:
    client = make_client(cookie_secure=True)

    response = client.post(LOGIN, json={"password": PASSWORD, "display_name": "Sam"})

    parts = {part.strip().lower() for part in response.headers["set-cookie"].split(";")}
    assert "secure" in parts


def test_wrong_password_is_401_with_the_spec_copy(client: TestClient) -> None:
    response = client.post(LOGIN, json={"password": "nope", "display_name": "Sam"})

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert response.json() == {
        "error": {
            "code": "INVALID_PASSWORD",
            "message": "That password isn't right.",
            "status": 401,
            "details": [],
        }
    }
    assert "set-cookie" not in response.headers


def test_sixth_attempt_is_429_with_retry_after(client: TestClient) -> None:
    for _ in range(5):
        client.post(LOGIN, json={"password": "nope", "display_name": "Sam"})

    response = client.post(LOGIN, json={"password": PASSWORD, "display_name": "Sam"})

    assert response.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert response.json()["error"]["code"] == "RATE_LIMITED"
    assert response.json()["error"]["message"] == "Too many attempts. Try again in a minute."
    assert int(response.headers["retry-after"]) >= 1


@pytest.mark.parametrize(
    "body",
    [
        {"password": PASSWORD},
        {"password": PASSWORD, "display_name": "   "},
        {"password": PASSWORD, "display_name": "x" * 41},
        {"display_name": "Sam"},
    ],
)
def test_bad_body_is_422(client: TestClient, body: dict[str, str]) -> None:
    response = client.post(LOGIN, json=body)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_login_disabled_without_a_password(make_client: Callable[..., TestClient]) -> None:
    client = make_client(dispatcher_password=None)

    response = client.post(LOGIN, json={"password": PASSWORD, "display_name": "Sam"})

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert response.json()["error"]["code"] == "LOGIN_DISABLED"


def test_logout_clears_the_cookie_and_me_is_401(client: TestClient) -> None:
    client.post(LOGIN, json={"password": PASSWORD, "display_name": "Sam"})

    response = client.post(LOGOUT, json={})

    assert response.status_code == HTTPStatus.NO_CONTENT
    cookie = response.headers["set-cookie"].lower()
    assert cookie.startswith(f"{SESSION_COOKIE_NAME}=")
    assert "max-age=0" in cookie
    assert SESSION_COOKIE_NAME not in client.cookies
    assert client.get(ME).status_code == HTTPStatus.UNAUTHORIZED


def test_logout_works_without_a_session(client: TestClient) -> None:
    assert client.post(LOGOUT, json={}).status_code == HTTPStatus.NO_CONTENT


def test_me_without_a_cookie_is_401(client: TestClient) -> None:
    response = client.get(ME)

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
