from datetime import UTC, datetime, timedelta

import pytest

from app.domain.auth import DispatcherSession
from app.security.session_token import SessionTokens

SECRET = "a" * 32
OTHER_SECRET = "b" * 32
TTL = timedelta(hours=12)
NOW = datetime(2026, 12, 22, 14, 0, tzinfo=UTC)


@pytest.fixture
def tokens() -> SessionTokens:
    return SessionTokens(secret=SECRET, ttl=TTL)


def test_round_trip_returns_the_session(tokens: SessionTokens) -> None:
    token = tokens.sign("Sam", NOW)

    session = tokens.verify(token, NOW + timedelta(minutes=5))

    assert session == DispatcherSession(display_name="Sam", issued_at=NOW, expires_at=NOW + TTL)


def test_expires_at_is_issued_plus_ttl(tokens: SessionTokens) -> None:
    session = tokens.verify(tokens.sign("Sam", NOW), NOW)

    assert session is not None
    assert session.expires_at - session.issued_at == TTL


def test_non_ascii_name_survives(tokens: SessionTokens) -> None:
    session = tokens.verify(tokens.sign("Zoë Ñúñez", NOW), NOW)

    assert session is not None
    assert session.display_name == "Zoë Ñúñez"


def test_tampered_token_is_rejected(tokens: SessionTokens) -> None:
    token = tokens.sign("Sam", NOW)
    body, signature = token.rsplit(".", 1)
    flipped = ("A" if signature[0] != "A" else "B") + signature[1:]

    assert tokens.verify(f"{body}.{flipped}", NOW) is None
    assert tokens.verify(token + "x", NOW) is None


def test_garbage_is_rejected(tokens: SessionTokens) -> None:
    assert tokens.verify("", NOW) is None
    assert tokens.verify("not-a-token", NOW) is None


def test_expired_by_one_second_is_rejected(tokens: SessionTokens) -> None:
    token = tokens.sign("Sam", NOW)

    assert tokens.verify(token, NOW + TTL) is not None
    assert tokens.verify(token, NOW + TTL + timedelta(seconds=1)) is None


def test_token_from_the_future_is_rejected(tokens: SessionTokens) -> None:
    token = tokens.sign("Sam", NOW + timedelta(hours=1))

    assert tokens.verify(token, NOW) is None


def test_other_secret_is_rejected(tokens: SessionTokens) -> None:
    other = SessionTokens(secret=OTHER_SECRET, ttl=TTL)

    assert other.verify(tokens.sign("Sam", NOW), NOW) is None


def test_naive_now_is_refused(tokens: SessionTokens) -> None:
    with pytest.raises(ValueError, match="timezone"):
        tokens.sign("Sam", datetime(2026, 12, 22, 14, 0))
