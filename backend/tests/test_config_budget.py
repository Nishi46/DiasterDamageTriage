"""The Gemini free-tier budget settings (week 2, task 1.7)."""

import pytest
from pydantic import ValidationError

from app.config import Settings


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in ("GEMINI_DAILY_REQUEST_BUDGET", "GEMINI_RPM"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_budget_defaults_sit_below_the_free_tier(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)

    assert settings.gemini_daily_request_budget == 200
    assert settings.gemini_rpm == 8


def test_budget_reads_from_the_environment(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("GEMINI_DAILY_REQUEST_BUDGET", "50")
    clean_env.setenv("GEMINI_RPM", "4")

    settings = Settings(_env_file=None)

    assert settings.gemini_daily_request_budget == 50
    assert settings.gemini_rpm == 4


@pytest.mark.parametrize("name", ["GEMINI_DAILY_REQUEST_BUDGET", "GEMINI_RPM"])
def test_zero_budget_is_rejected(clean_env: pytest.MonkeyPatch, name: str) -> None:
    clean_env.setenv(name, "0")

    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)
