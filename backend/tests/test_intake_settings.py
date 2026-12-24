"""Intake settings (Feature 2, task 2). Queue settings are covered in test_config.py."""

import pytest
from pydantic import ValidationError

from app.config import SIMULATOR_TOKEN_MIN_LENGTH, MediaStoreKind, Settings
from app.domain.geo import BBox, LonLat

INTAKE_ENV_VARS = (
    "TOWN_NAME",
    "TOWN_BBOX",
    "TOWN_CENTER",
    "TOWN_TZ",
    "INTAKE_GOOD_ACCURACY_M",
    "MANUAL_PIN_ACCURACY_M",
    "EXIF_MAX_AGE_H",
    "EXIF_ASSUMED_ACCURACY_M",
    "INTAKE_RATE_LIMIT_PER_MIN",
    "INTAKE_STATUS_RATE_LIMIT_PER_MIN",
    "MAX_PHOTO_BYTES",
    "MAX_PHOTO_PIXELS",
    "PHOTO_MAX_SIDE_PX",
    "PHOTO_JPEG_QUALITY",
    "MEDIA_STORE",
    "MEDIA_LOCAL_DIR",
    "MEDIA_PUBLIC_BASE_URL",
    "SUPABASE_URL",
    "SUPABASE_SERVICE_KEY",
    "SUPABASE_BUCKET",
    "INTAKE_PASSCODE",
    "SIMULATOR_TOKEN",
    "VOICE_ENABLED",
)


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in INTAKE_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_defaults_load(env: pytest.MonkeyPatch) -> None:
    s = Settings(_env_file=None)

    assert s.town_name == "Pleasanton"
    assert s.town_bbox == BBox(min_lon=-121.95, min_lat=37.61, max_lon=-121.80, max_lat=37.71)
    assert s.town_center == LonLat(lon=-121.8747, lat=37.6624)
    assert s.town_tz == "America/Los_Angeles"
    assert s.intake_good_accuracy_m == 100
    assert s.manual_pin_accuracy_m == 30
    assert s.exif_max_age_h == 48
    assert s.exif_assumed_accuracy_m == 50
    assert s.intake_rate_limit_per_min == 10
    assert s.intake_status_rate_limit_per_min == 30
    assert s.max_photo_bytes == 10_485_760
    assert s.max_photo_pixels == 40_000_000
    assert s.photo_max_side_px == 1600
    assert s.photo_jpeg_quality == 85
    assert s.media_store is MediaStoreKind.LOCAL
    assert str(s.media_local_dir) == "media"
    assert s.media_public_base_url == "/media"
    assert s.intake_passcode is None
    assert s.simulator_token is None
    assert s.voice_enabled is False


def test_town_settings_parse_from_comma_lists(env: pytest.MonkeyPatch) -> None:
    env.setenv("TOWN_BBOX", "0,0,2,2")
    env.setenv("TOWN_CENTER", "1,1")

    s = Settings(_env_file=None)

    assert s.town_bbox == BBox(min_lon=0, min_lat=0, max_lon=2, max_lat=2)
    assert s.town_center == LonLat(lon=1, lat=1)


def test_bbox_with_min_not_below_max_fails(env: pytest.MonkeyPatch) -> None:
    env.setenv("TOWN_BBOX", "-121.80,37.61,-121.95,37.71")
    with pytest.raises(ValidationError, match="town_bbox"):
        Settings(_env_file=None)


def test_center_outside_the_box_fails(env: pytest.MonkeyPatch) -> None:
    env.setenv("TOWN_CENTER", "-122.5,37.66")
    with pytest.raises(ValidationError, match="town_center"):
        Settings(_env_file=None)


def test_unknown_time_zone_fails(env: pytest.MonkeyPatch) -> None:
    env.setenv("TOWN_TZ", "Mars/Olympus_Mons")
    with pytest.raises(ValidationError, match="town_tz"):
        Settings(_env_file=None)


def test_supabase_store_needs_url_key_and_bucket(env: pytest.MonkeyPatch) -> None:
    env.setenv("MEDIA_STORE", "supabase")
    env.setenv("SUPABASE_URL", "https://example.supabase.co")
    with pytest.raises(ValidationError, match="supabase"):
        Settings(_env_file=None)

    env.setenv("SUPABASE_SERVICE_KEY", "key")
    env.setenv("SUPABASE_BUCKET", "photos")
    assert Settings(_env_file=None).media_store is MediaStoreKind.SUPABASE


def test_empty_passcode_and_token_count_as_unset(env: pytest.MonkeyPatch) -> None:
    env.setenv("INTAKE_PASSCODE", "")
    env.setenv("SIMULATOR_TOKEN", "   ")
    s = Settings(_env_file=None)
    assert s.intake_passcode is None
    assert s.simulator_token is None


def test_secrets_never_appear_in_repr(env: pytest.MonkeyPatch) -> None:
    env.setenv("INTAKE_PASSCODE", "passcode-value-123")
    env.setenv("SIMULATOR_TOKEN", "simulator-token-456-long-enough-for-32")
    env.setenv("SUPABASE_SERVICE_KEY", "supabase-key-789")

    s = Settings(_env_file=None)

    assert s.intake_passcode is not None
    assert s.intake_passcode.get_secret_value() == "passcode-value-123"
    text = repr(s) + str(s)
    for secret in (
        "passcode-value-123",
        "simulator-token-456-long-enough-for-32",
        "supabase-key-789",
    ):
        assert secret not in text


@pytest.mark.parametrize(
    ("name", "value"),
    [("PHOTO_JPEG_QUALITY", "0"), ("PHOTO_JPEG_QUALITY", "101"), ("MAX_PHOTO_BYTES", "0")],
)
def test_out_of_range_numbers_fail(env: pytest.MonkeyPatch, name: str, value: str) -> None:
    env.setenv(name, value)
    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)


def test_a_short_simulator_token_stops_the_settings_loading(env: pytest.MonkeyPatch) -> None:
    # The token skips the rate limit and sets received times, so it must not be guessable.
    env.setenv("SIMULATOR_TOKEN", "x" * (SIMULATOR_TOKEN_MIN_LENGTH - 1))
    with pytest.raises(ValidationError, match=f"at least {SIMULATOR_TOKEN_MIN_LENGTH}"):
        Settings(_env_file=None)


def test_a_long_enough_simulator_token_is_kept(env: pytest.MonkeyPatch) -> None:
    token = "x" * SIMULATOR_TOKEN_MIN_LENGTH
    env.setenv("SIMULATOR_TOKEN", token)
    s = Settings(_env_file=None)
    assert s.simulator_token is not None
    assert s.simulator_token.get_secret_value() == token
    assert SIMULATOR_TOKEN_MIN_LENGTH == 32
