"""Merge settings (Feature 5). Feature 9 tunes them; the confidence threshold is D9's
`EXTRACTION_MIN_CONFIDENCE` (contracts R13), so there is no merge-specific one."""

from typing import Any

import pytest
from pydantic import ValidationError

from app.config import Settings

MERGE_ENV_VARS = (
    "MERGE_MAX_DISTANCE_M",
    "MERGE_TIME_WINDOW_H",
    "MERGE_MIN_SIMILARITY",
    "MERGE_ALLOW_INCIDENT_MERGE",
    "MERGE_MIN_RADIUS_M",
    "MERGE_MAX_CANDIDATES",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in MERGE_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_defaults_match_the_spec(clean_env: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)

    assert settings.merge_max_distance_m == 150
    assert settings.merge_time_window_h == 12
    assert settings.merge_min_similarity == 0.75
    assert settings.merge_allow_incident_merge is True
    assert settings.merge_min_radius_m == 10
    assert settings.merge_max_candidates == 200


def test_there_is_no_merge_min_confidence() -> None:
    assert "merge_min_confidence" not in Settings.model_fields


def test_environment_overrides_defaults(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("MERGE_MAX_DISTANCE_M", "200")
    clean_env.setenv("MERGE_TIME_WINDOW_H", "6")
    clean_env.setenv("MERGE_MIN_SIMILARITY", "0.8")
    clean_env.setenv("MERGE_ALLOW_INCIDENT_MERGE", "false")
    clean_env.setenv("MERGE_MIN_RADIUS_M", "15")
    clean_env.setenv("MERGE_MAX_CANDIDATES", "50")

    settings = Settings(_env_file=None)

    assert settings.merge_max_distance_m == 200
    assert settings.merge_time_window_h == 6
    assert settings.merge_min_similarity == 0.8
    assert settings.merge_allow_incident_merge is False
    assert settings.merge_min_radius_m == 15
    assert settings.merge_max_candidates == 50


@pytest.mark.parametrize("value", [0, -0.1, 1.5])
def test_similarity_must_be_above_0_and_at_most_1(value: float) -> None:
    with pytest.raises(ValidationError, match="merge_min_similarity"):
        Settings(_env_file=None, merge_min_similarity=value)


def test_similarity_of_exactly_1_is_allowed() -> None:
    assert Settings(_env_file=None, merge_min_similarity=1).merge_min_similarity == 1


@pytest.mark.parametrize(
    "field", ["merge_max_distance_m", "merge_time_window_h", "merge_min_radius_m"]
)
@pytest.mark.parametrize("value", [0, -1])
def test_distance_window_and_radius_must_be_positive(field: str, value: float) -> None:
    overrides: dict[str, Any] = {field: value}
    with pytest.raises(ValidationError, match=field):
        Settings(_env_file=None, **overrides)


@pytest.mark.parametrize("value", [0, -1])
def test_max_candidates_must_be_positive(value: int) -> None:
    with pytest.raises(ValidationError, match="merge_max_candidates"):
        Settings(_env_file=None, merge_max_candidates=value)
