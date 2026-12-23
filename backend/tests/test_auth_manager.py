from datetime import UTC, datetime, timedelta

import pytest

from app.domain.auth import DispatcherSession, LoginFailure, LoginRejected, LoginSucceeded
from app.managers.auth_manager import DISPATCHER_LOGIN_BUCKET, AuthManager
from app.rate_limit import RateLimiter
from app.security.session_token import SessionTokens

PASSWORD = "correct horse"
SECRET = "k" * 32
TTL = timedelta(hours=12)
NOW = datetime(2026, 12, 22, 14, 0, tzinfo=UTC)
LIMIT = 5
IP = "203.0.113.7"


def _manager(
    *, password: str | None = PASSWORD, secret: str | None = SECRET, limit: int = LIMIT
) -> AuthManager:
    return AuthManager(
        password=password,
        tokens=SessionTokens(secret=secret, ttl=TTL) if secret else None,
        limiter=RateLimiter({DISPATCHER_LOGIN_BUCKET: limit}),
        clock=lambda: NOW,
    )


@pytest.fixture
def manager() -> AuthManager:
    return _manager()


def test_right_password_returns_a_session_and_token(manager: AuthManager) -> None:
    result = manager.login(PASSWORD, "Sam", IP)

    assert isinstance(result, LoginSucceeded)
    assert result.session == DispatcherSession(
        display_name="Sam", issued_at=NOW, expires_at=NOW + TTL
    )
    assert manager.read(result.token) == result.session


def test_display_name_is_trimmed(manager: AuthManager) -> None:
    result = manager.login(PASSWORD, "  Sam  ", IP)

    assert isinstance(result, LoginSucceeded)
    assert result.session.display_name == "Sam"


def test_wrong_password_is_rejected(manager: AuthManager) -> None:
    assert manager.login("wrong", "Sam", IP) == LoginRejected(LoginFailure.INVALID_PASSWORD)


def test_password_is_not_trimmed(manager: AuthManager) -> None:
    result = manager.login(f" {PASSWORD} ", "Sam", IP)

    assert result == LoginRejected(LoginFailure.INVALID_PASSWORD)


def test_non_ascii_password_compares_safely() -> None:
    manager = _manager(password="pässwörd")

    assert isinstance(manager.login("pässwörd", "Sam", IP), LoginSucceeded)
    assert manager.login("passwort", "Sam", IP) == LoginRejected(LoginFailure.INVALID_PASSWORD)


def test_sixth_attempt_is_limited_even_with_the_right_password(manager: AuthManager) -> None:
    for _ in range(LIMIT):
        manager.login("wrong", "Sam", IP)

    result = manager.login(PASSWORD, "Sam", IP)

    assert isinstance(result, LoginRejected)
    assert result.reason is LoginFailure.RATE_LIMITED
    assert result.retry_after_s is not None and result.retry_after_s >= 1


def test_successful_attempts_count_too(manager: AuthManager) -> None:
    for _ in range(LIMIT):
        assert isinstance(manager.login(PASSWORD, "Sam", IP), LoginSucceeded)

    result = manager.login(PASSWORD, "Sam", IP)

    assert isinstance(result, LoginRejected)
    assert result.reason is LoginFailure.RATE_LIMITED


def test_limit_is_per_ip(manager: AuthManager) -> None:
    for _ in range(LIMIT):
        manager.login("wrong", "Sam", IP)

    assert isinstance(manager.login(PASSWORD, "Sam", "198.51.100.1"), LoginSucceeded)


@pytest.mark.parametrize("name", ["", "   ", "x" * 41])
def test_bad_display_name_is_rejected(manager: AuthManager, name: str) -> None:
    assert manager.login(PASSWORD, name, IP) == LoginRejected(LoginFailure.INVALID_DISPLAY_NAME)


def test_forty_character_name_is_allowed(manager: AuthManager) -> None:
    assert isinstance(manager.login(PASSWORD, "x" * 40, IP), LoginSucceeded)


@pytest.mark.parametrize(
    ("password", "secret"), [(None, SECRET), (PASSWORD, None), ("", SECRET), (None, None)]
)
def test_login_disabled_without_password_or_secret(
    password: str | None, secret: str | None
) -> None:
    manager = _manager(password=password, secret=secret)

    assert manager.login(PASSWORD, "Sam", IP) == LoginRejected(LoginFailure.LOGIN_DISABLED)
    assert manager.login("", "Sam", IP) == LoginRejected(LoginFailure.LOGIN_DISABLED)


def test_read_rejects_garbage_and_disabled(manager: AuthManager) -> None:
    assert manager.read("garbage") is None
    assert manager.read(None) is None
    assert _manager(secret=None).read("anything") is None


def test_unsetting_the_password_ends_existing_sessions(manager: AuthManager) -> None:
    result = manager.login(PASSWORD, "Sam", IP)
    assert isinstance(result, LoginSucceeded)

    assert _manager(password=None).read(result.token) is None
