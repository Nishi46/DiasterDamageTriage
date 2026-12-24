from dataclasses import asdict

import pytest

from app.config import Settings
from app.domain.geo import BBox, LonLat
from app.domain.public_config import PublicConfig
from app.managers.config_manager import ConfigManager


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in ("INTAKE_PASSCODE", "SIMULATOR_TOKEN", "VOICE_ENABLED", "TOWN_NAME"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_defaults_come_through(env: pytest.MonkeyPatch) -> None:
    config = ConfigManager(Settings(_env_file=None)).public_config()

    assert config == PublicConfig(
        town_name="Pleasanton",
        town_bbox=BBox(min_lon=-121.95, min_lat=37.61, max_lon=-121.80, max_lat=37.71),
        town_center=LonLat(lon=-121.8747, lat=37.6624),
        passcode_required=False,
        voice_enabled=False,
        good_accuracy_m=100,
        max_photo_bytes=10_485_760,
        max_text_length=2000,
    )


def test_passcode_required_follows_the_setting(env: pytest.MonkeyPatch) -> None:
    env.setenv("INTAKE_PASSCODE", "open-sesame-42")
    env.setenv("SIMULATOR_TOKEN", "sim-token-99-long-enough-for-thirty-two")
    env.setenv("VOICE_ENABLED", "true")

    config = ConfigManager(Settings(_env_file=None)).public_config()

    assert config.passcode_required is True
    assert config.voice_enabled is True
    dumped = repr(asdict(config))
    assert "open-sesame-42" not in dumped
    assert "sim-token-99-long-enough-for-thirty-two" not in dumped
