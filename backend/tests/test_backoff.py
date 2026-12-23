import pytest

from app.config import Settings
from app.queue.backoff import backoff


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, queue_backoff_base_s=2, queue_backoff_max_s=60)


def test_doubles_from_base_then_caps(settings: Settings) -> None:
    delays = [backoff(attempt, settings) for attempt in range(1, 8)]

    assert delays == [2, 4, 8, 16, 32, 60, 60]


def test_never_exceeds_cap_even_for_huge_attempts(settings: Settings) -> None:
    assert backoff(10_000, settings) == 60


def test_uses_injected_settings() -> None:
    settings = Settings(_env_file=None, queue_backoff_base_s=0.5, queue_backoff_max_s=3)

    assert [backoff(attempt, settings) for attempt in range(1, 5)] == [0.5, 1, 2, 3]


@pytest.mark.parametrize("attempt", [0, -1])
def test_rejects_attempts_below_one(settings: Settings, attempt: int) -> None:
    with pytest.raises(ValueError, match="attempt"):
        backoff(attempt, settings)
