"""Wiring for work orders (Feature 8, task 19): the rules check at startup and the writer."""

from pathlib import Path

import pytest
import yaml
from pydantic import SecretStr

from app.api.deps import build_description_writer
from app.config import Settings
from app.main import create_app
from app.work_orders.rules import DEFAULT_RULES_PATH, WorkOrderRulesError


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]


def test_a_broken_rules_file_stops_create_app(tmp_path: Path) -> None:
    data = yaml.safe_load(DEFAULT_RULES_PATH.read_text())
    del data["types"]["flooding"]
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(data))

    with pytest.raises(WorkOrderRulesError, match="flooding"):
        create_app(_settings(work_order_rules_path=path))


def test_a_missing_rules_file_stops_create_app(tmp_path: Path) -> None:
    with pytest.raises(WorkOrderRulesError):
        create_app(_settings(work_order_rules_path=tmp_path / "missing.yaml"))


def test_an_unknown_prompt_version_stops_create_app() -> None:
    with pytest.raises(ValueError, match="wo-v99"):
        create_app(_settings(work_order_prompt_version="wo-v99"))


def test_create_app_keeps_the_rules_on_the_app() -> None:
    app = create_app(_settings())

    assert app.state.work_order_rules.types["fallen_tree"].crew_type == "tree_crew"


def test_no_key_means_no_model() -> None:
    assert build_description_writer(_settings(gemini_api_key=None)).has_model is False


def test_a_blank_key_means_no_model() -> None:
    assert build_description_writer(_settings(gemini_api_key=SecretStr("  "))).has_model is False


def test_use_llm_false_means_no_model() -> None:
    settings = _settings(gemini_api_key=SecretStr("k"), work_order_use_llm=False)

    assert build_description_writer(settings).has_model is False


def test_a_key_builds_a_model_without_opening_a_socket() -> None:
    """pytest-socket fails this test if building the client connects anywhere."""
    writer = build_description_writer(_settings(gemini_api_key=SecretStr("test-key")))

    assert writer.has_model is True
