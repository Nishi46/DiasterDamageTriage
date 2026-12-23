from pathlib import Path

import pytest

from app.api.deps import (
    get_config_manager,
    get_media_store,
    get_rate_limiter,
    location_rules_from,
    photo_limits_from,
)
from app.api.intake_access import get_intake_access
from app.config import Settings
from app.managers.auth_manager import DISPATCHER_LOGIN_BUCKET
from app.media.local import LocalMediaStore


def test_the_shared_limiter_is_one_object_per_process() -> None:
    assert get_rate_limiter() is get_rate_limiter()


def test_the_shared_limiter_has_the_intake_and_login_buckets() -> None:
    assert get_rate_limiter().peek("intake", "203.0.113.250").allowed
    assert get_rate_limiter().peek(DISPATCHER_LOGIN_BUCKET, "203.0.113.250").allowed


def test_overriding_settings_gives_a_temp_dir_media_store(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, media_local_dir=tmp_path)
    store = get_media_store(settings)
    assert isinstance(store, LocalMediaStore)
    store.put("a/b.jpg", b"x", "image/jpeg")
    assert (tmp_path / "a" / "b.jpg").read_bytes() == b"x"


def test_supabase_store_is_not_available_yet(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        media_store="supabase",
        supabase_url="https://example.supabase.co",
        supabase_service_key="k",
        supabase_bucket="b",
    )
    with pytest.raises(NotImplementedError, match="task 24"):
        get_media_store(settings)


def test_rules_and_limits_come_from_settings() -> None:
    settings = Settings(_env_file=None, manual_pin_accuracy_m=25, photo_max_side_px=1200)
    assert location_rules_from(settings).manual_pin_accuracy_m == 25
    assert photo_limits_from(settings).max_side_px == 1200
    assert photo_limits_from(settings).tz.key == settings.town_tz


def test_config_manager_is_built_from_settings() -> None:
    settings = Settings(_env_file=None, town_name="Testville", town_center="-121.9,37.65")
    assert get_config_manager(settings).public_config().town_name == "Testville"


def test_w1_intake_access_is_always_resident() -> None:
    assert get_intake_access().simulator is False
