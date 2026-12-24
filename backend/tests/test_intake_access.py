"""get_intake_access: simulator rights from X-Simulator-Token (contracts R6)."""

import pytest

from app.api.intake_access import get_intake_access
from app.config import Settings

TOKEN = "sim-token-0123456789-0123456789-0123"


def _settings(token: str | None) -> Settings:
    return Settings(_env_file=None, simulator_token=token)


def test_a_matching_token_grants_simulator_rights() -> None:
    assert get_intake_access(_settings(TOKEN), TOKEN).simulator is True


@pytest.mark.parametrize("header", ["wrong-token", TOKEN + "x", TOKEN[:-1], "", " " + TOKEN])
def test_a_wrong_token_is_a_resident(header: str) -> None:
    assert get_intake_access(_settings(TOKEN), header).simulator is False


def test_a_missing_header_is_a_resident() -> None:
    assert get_intake_access(_settings(TOKEN), None).simulator is False


def test_a_header_is_ignored_when_the_setting_is_unset() -> None:
    assert get_intake_access(_settings(None), TOKEN).simulator is False


@pytest.mark.parametrize("blank", ["", "   "])
def test_an_empty_setting_grants_nothing_even_to_an_empty_header(blank: str) -> None:
    settings = _settings(blank)
    assert get_intake_access(settings, "").simulator is False
    assert get_intake_access(settings, blank).simulator is False
