"""Settings added by Feature 3 (the extraction worker), and the worker's startup check."""

import pytest
from pydantic import ValidationError

from app.config import Settings, WorkerSettingsError, check_worker_settings
from app.domain.enums import EmbeddingProvider, ExtractionMode

EXTRACTION_ENV_VARS = (
    "EXTRACTION_MODE",
    "PROMPT_VERSION",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "GEMINI_EMBEDDING_MODEL",
    "MODEL_TIMEOUT_S",
    "EMBEDDING_PROVIDER",
    "WORKER_CONCURRENCY",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in EXTRACTION_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_defaults_load(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)

    assert settings.extraction_mode is ExtractionMode.LIVE
    assert settings.prompt_version == "v1"
    assert settings.gemini_api_key is None
    assert settings.gemini_model == "gemini-3.5-flash-lite"
    assert settings.gemini_embedding_model == "gemini-embedding-001"
    assert settings.model_timeout_s == 30
    assert settings.embedding_provider is EmbeddingProvider.GEMINI
    assert settings.worker_concurrency == 2


def test_settings_load_without_a_key_so_the_api_can_start(clean_env: pytest.MonkeyPatch) -> None:
    # The API process shares Settings; only the worker needs a model key.
    Settings(_env_file=None, extraction_mode=ExtractionMode.LIVE)


def test_api_key_is_secret(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("GEMINI_API_KEY", "abc123")

    settings = Settings(_env_file=None)

    assert settings.gemini_api_key is not None
    assert settings.gemini_api_key.get_secret_value() == "abc123"
    assert "abc123" not in repr(settings)


def test_unknown_mode_is_rejected(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("EXTRACTION_MODE", "dry-run")

    with pytest.raises(ValidationError, match="extraction_mode"):
        Settings(_env_file=None)


def test_zero_concurrency_is_rejected(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("WORKER_CONCURRENCY", "0")

    with pytest.raises(ValidationError, match="worker_concurrency"):
        Settings(_env_file=None)


def test_embedding_model_is_derived_from_the_provider(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None, gemini_embedding_model="gemini-embedding-002")

    assert settings.embedding_model == "gemini-embedding-002"


def test_live_mode_without_a_key_fails_naming_the_setting(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None, extraction_mode=ExtractionMode.LIVE)

    with pytest.raises(WorkerSettingsError, match="GEMINI_API_KEY"):
        check_worker_settings(settings)


def test_live_mode_with_a_key_is_valid(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None, gemini_api_key="k")

    check_worker_settings(settings)


def test_blank_key_counts_as_missing(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None, gemini_api_key="  ")

    with pytest.raises(WorkerSettingsError, match="GEMINI_API_KEY"):
        check_worker_settings(settings)


def test_replay_mode_needs_no_key(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None, extraction_mode=ExtractionMode.REPLAY)

    check_worker_settings(settings)


def test_ollama_embeddings_are_rejected_until_the_adapter_exists(
    clean_env: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        _env_file=None, gemini_api_key="k", embedding_provider=EmbeddingProvider.OLLAMA
    )

    with pytest.raises(WorkerSettingsError, match="EMBEDDING_PROVIDER"):
        check_worker_settings(settings)


def test_embedding_retry_delay_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EMBEDDING_MAX_RETRY_DELAY_S", raising=False)
    assert Settings(_env_file=None).embedding_max_retry_delay_s == 3600

    monkeypatch.setenv("EMBEDDING_MAX_RETRY_DELAY_S", "0")
    with pytest.raises(ValidationError, match="embedding_max_retry_delay_s"):
        Settings(_env_file=None)
