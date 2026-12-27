import pytest
from pydantic import ValidationError

from app.config import DEFAULT_WORK_ORDER_RULES_PATH, Settings


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]


def test_defaults() -> None:
    settings = _settings()

    assert settings.work_order_use_llm is True
    assert settings.work_order_llm_timeout_s == 8
    assert settings.work_order_llm_reserve == 20
    assert settings.work_order_prompt_version == "wo-v1"
    assert settings.work_order_rules_path == DEFAULT_WORK_ORDER_RULES_PATH


def test_the_default_rules_path_exists() -> None:
    assert DEFAULT_WORK_ORDER_RULES_PATH.is_file()


def test_use_llm_false_parses_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORK_ORDER_USE_LLM", "false")

    assert _settings().work_order_use_llm is False


@pytest.mark.parametrize("value", [0, -1])
def test_timeout_must_be_positive(value: float) -> None:
    with pytest.raises(ValidationError, match="work_order_llm_timeout_s"):
        _settings(work_order_llm_timeout_s=value)


def test_reserve_must_not_be_negative() -> None:
    with pytest.raises(ValidationError, match="work_order_llm_reserve"):
        _settings(work_order_llm_reserve=-1)


def test_reserve_at_the_daily_budget_is_rejected_naming_both_settings() -> None:
    with pytest.raises(ValidationError) as caught:
        _settings(work_order_llm_reserve=200, gemini_daily_request_budget=200)

    message = str(caught.value)
    assert "work_order_llm_reserve" in message
    assert "gemini_daily_request_budget" in message


def test_reserve_below_the_daily_budget_is_allowed() -> None:
    assert _settings(work_order_llm_reserve=199, gemini_daily_request_budget=200)


def test_prompt_version_must_not_be_empty() -> None:
    with pytest.raises(ValidationError, match="work_order_prompt_version"):
        _settings(work_order_prompt_version="")
