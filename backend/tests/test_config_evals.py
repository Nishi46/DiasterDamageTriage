"""Settings added by Feature 9 (evals and the storm simulator)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app

EVAL_ENV_VARS = (
    "EVAL_DATABASE_URL",
    "STORM_DATABASE_URL",
    "RECORD_DATABASE_URL",
    "REPLAY_CACHE_DIR",
    "REPLAY_MODEL",
    "EVALS_DIR",
    "GEMINI_MODEL",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in EVAL_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_defaults(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)

    assert settings.eval_database_url == (
        "postgresql+psycopg://triage:triage@localhost:5435/triage_eval"
    )
    assert settings.storm_database_url == (
        "postgresql+psycopg://triage:triage@localhost:5435/triage_storm_eval"
    )
    assert settings.record_database_url == (
        "postgresql+psycopg://triage:triage@localhost:5435/triage_record_eval"
    )
    assert settings.replay_cache_dir == Path("../evals/cache")
    assert settings.evals_dir == Path("../evals")


def test_env_vars_override(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("EVAL_DATABASE_URL", "postgresql+psycopg://u:p@h:1/a_eval")
    clean_env.setenv("STORM_DATABASE_URL", "postgresql+psycopg://u:p@h:1/b_eval")
    clean_env.setenv("RECORD_DATABASE_URL", "postgresql+psycopg://u:p@h:1/c_eval")
    clean_env.setenv("REPLAY_CACHE_DIR", "/data/cache")
    clean_env.setenv("REPLAY_MODEL", "gemini-recorded")
    clean_env.setenv("EVALS_DIR", "/data/evals")

    settings = Settings(_env_file=None)

    assert settings.eval_database_url.endswith("/a_eval")
    assert settings.storm_database_url.endswith("/b_eval")
    assert settings.record_database_url.endswith("/c_eval")
    assert settings.replay_cache_dir == Path("/data/cache")
    assert settings.replay_model == "gemini-recorded"
    assert settings.evals_dir == Path("/data/evals")


def test_replay_model_falls_back_to_the_gemini_model(clean_env: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None).replay_model == Settings(_env_file=None).gemini_model
    assert Settings(_env_file=None, gemini_model="gemini-x").replay_model == "gemini-x"


def test_blank_replay_model_falls_back_too(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("REPLAY_MODEL", "  ")
    assert Settings(_env_file=None, gemini_model="gemini-y").replay_model == "gemini-y"


def test_none_of_them_is_in_the_public_config(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(
        _env_file=None,
        eval_database_url="postgresql+psycopg://u:p@h:1/secret_one_eval",
        replay_cache_dir=Path("/very/private/cache"),
        replay_model="recorded-model-name",
        evals_dir=Path("/very/private/evals"),
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings

    body = TestClient(app).get("/api/v1/config").text

    for value in ("secret_one_eval", "/very/private", "recorded-model-name", "_eval"):
        assert value not in body
