import pytest
from pydantic import ValidationError

from app.config import Settings

QUEUE_ENV_VARS = (
    "QUEUE_LEASE_S",
    "QUEUE_MAX_ATTEMPTS",
    "QUEUE_BACKOFF_BASE_S",
    "QUEUE_BACKOFF_MAX_S",
    "QUEUE_POLL_INTERVAL_S",
    "WORKER_ID",
    "WORKER_TOPIC",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in QUEUE_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_defaults_load(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)

    assert settings.queue_lease_s == 60
    assert settings.queue_max_attempts == 5
    assert settings.queue_backoff_base_s == 2
    assert settings.queue_backoff_max_s == 60
    assert settings.queue_poll_interval_s == 1
    assert settings.worker_id
    assert settings.worker_topic == "extract_report"
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert settings.test_database_url.startswith("postgresql+psycopg://")


def test_environment_overrides_defaults(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("QUEUE_LEASE_S", "15")
    clean_env.setenv("QUEUE_MAX_ATTEMPTS", "3")
    clean_env.setenv("WORKER_ID", "worker-7")
    clean_env.setenv("DATABASE_URL", "postgresql+psycopg://u:p@h:1/d")

    settings = Settings(_env_file=None)

    assert settings.queue_lease_s == 15
    assert settings.queue_max_attempts == 3
    assert settings.worker_id == "worker-7"
    assert settings.database_url == "postgresql+psycopg://u:p@h:1/d"


def test_invalid_value_fails_with_field_name(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("QUEUE_MAX_ATTEMPTS", "not-a-number")

    with pytest.raises(ValidationError, match="queue_max_attempts"):
        Settings(_env_file=None)


def test_non_positive_timing_is_rejected(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("QUEUE_LEASE_S", "0")

    with pytest.raises(ValidationError, match="queue_lease_s"):
        Settings(_env_file=None)


def test_backoff_cap_below_base_is_rejected(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("QUEUE_BACKOFF_BASE_S", "10")
    clean_env.setenv("QUEUE_BACKOFF_MAX_S", "5")

    with pytest.raises(ValidationError, match="queue_backoff_max_s"):
        Settings(_env_file=None)


def test_priority_rules_path_defaults_to_the_packaged_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PRIORITY_RULES_PATH", raising=False)
    settings = Settings(_env_file=None)

    assert settings.priority_rules_path.is_absolute()
    assert settings.priority_rules_path.is_file()
    assert settings.priority_rules_path.name == "rules.yaml"


def test_priority_rules_path_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRIORITY_RULES_PATH", "/etc/triage/rules.yaml")

    assert str(Settings(_env_file=None).priority_rules_path) == "/etc/triage/rules.yaml"


def test_recompute_chunking_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PRIORITY_RECOMPUTE_CHUNK_SIZE", raising=False)
    monkeypatch.delenv("PRIORITY_RECOMPUTE_MAX_CHUNKS", raising=False)
    settings = Settings(_env_file=None)

    assert settings.priority_recompute_chunk_size == 200
    assert settings.priority_recompute_max_chunks == 500
    with pytest.raises(ValidationError):
        Settings(_env_file=None, priority_recompute_chunk_size=0)
