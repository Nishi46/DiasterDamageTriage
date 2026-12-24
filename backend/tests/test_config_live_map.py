"""Settings added by Feature 4 (dispatcher auth and the incident map)."""

import pytest
from pydantic import ValidationError

from app.config import Settings

LIVE_MAP_ENV_VARS = (
    "DISPATCHER_PASSWORD",
    "SESSION_SECRET",
    "SESSION_TTL_H",
    "LOGIN_RATE_LIMIT_PER_MIN",
    "COOKIE_SECURE",
    "MAP_MAX_INCIDENTS",
)
VALID_SECRET = "s" * 32


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in LIVE_MAP_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_defaults_load(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)

    assert settings.dispatcher_password is None
    assert settings.session_secret is None
    assert settings.session_ttl_h == 12
    assert settings.login_rate_limit_per_min == 5
    assert settings.cookie_secure is False
    assert settings.map_max_incidents == 2000


def test_environment_overrides_defaults(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("DISPATCHER_PASSWORD", "open sesame")
    clean_env.setenv("SESSION_SECRET", VALID_SECRET)
    clean_env.setenv("SESSION_TTL_H", "2")
    clean_env.setenv("LOGIN_RATE_LIMIT_PER_MIN", "9")
    clean_env.setenv("COOKIE_SECURE", "true")
    clean_env.setenv("MAP_MAX_INCIDENTS", "50")

    settings = Settings(_env_file=None)

    assert settings.dispatcher_password is not None
    assert settings.dispatcher_password.get_secret_value() == "open sesame"
    assert settings.session_secret is not None
    assert settings.session_secret.get_secret_value() == VALID_SECRET
    assert settings.session_ttl_h == 2
    assert settings.login_rate_limit_per_min == 9
    assert settings.cookie_secure is True
    assert settings.map_max_incidents == 50


def test_short_session_secret_is_rejected(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("SESSION_SECRET", "s" * 10)

    with pytest.raises(ValidationError, match="session_secret"):
        Settings(_env_file=None)


def test_secrets_are_hidden_in_repr(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("DISPATCHER_PASSWORD", "open sesame")
    clean_env.setenv("SESSION_SECRET", VALID_SECRET)

    shown = repr(Settings(_env_file=None))

    assert "open sesame" not in shown
    assert VALID_SECRET not in shown


@pytest.mark.parametrize("name", ["SESSION_TTL_H", "LOGIN_RATE_LIMIT_PER_MIN", "MAP_MAX_INCIDENTS"])
def test_non_positive_values_are_rejected(clean_env: pytest.MonkeyPatch, name: str) -> None:
    clean_env.setenv(name, "0")

    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)


def test_a_whitespace_dispatcher_password_counts_as_unset() -> None:
    assert Settings(_env_file=None, dispatcher_password="   ").dispatcher_password is None


STREAM_DEFAULTS = {
    "STREAM_POLL_INTERVAL_S": 1,
    "STREAM_LOOKBACK_S": 5,
    "STREAM_BATCH_LIMIT": 1000,
    "STREAM_BUFFER_SIZE": 1000,
    "STREAM_STATS_INTERVAL_S": 5,
    "STREAM_HEARTBEAT_S": 15,
    "STREAM_RETRY_MS": 3000,
    "STREAM_MAX_SUBSCRIBERS": 50,
}


def test_stream_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in STREAM_DEFAULTS:
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert {name: getattr(settings, name.lower()) for name in STREAM_DEFAULTS} == STREAM_DEFAULTS


@pytest.mark.parametrize("name", sorted(set(STREAM_DEFAULTS) - {"STREAM_LOOKBACK_S"}))
def test_stream_settings_must_be_positive(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(name, "0")

    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)


def test_stream_lookback_may_be_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STREAM_LOOKBACK_S", "0")

    assert Settings(_env_file=None).stream_lookback_s == 0
