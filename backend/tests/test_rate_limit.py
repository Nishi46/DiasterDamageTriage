import pytest

from app.rate_limit import RateDecision, RateLimiter


@pytest.fixture
def limiter() -> RateLimiter:
    return RateLimiter({"intake": 10, "other": 2})


def test_the_eleventh_hit_in_a_minute_is_refused(limiter: RateLimiter) -> None:
    for _ in range(10):
        assert limiter.hit("intake", "1.2.3.4").allowed
    decision = limiter.hit("intake", "1.2.3.4")
    assert not decision.allowed
    assert 1 <= decision.retry_after_s <= 60


def test_an_allowed_hit_has_no_wait(limiter: RateLimiter) -> None:
    assert limiter.hit("intake", "k") == RateDecision(allowed=True, retry_after_s=0)


def test_keys_are_independent(limiter: RateLimiter) -> None:
    for _ in range(2):
        limiter.hit("other", "a")
    assert not limiter.hit("other", "a").allowed
    assert limiter.hit("other", "b").allowed


def test_buckets_are_independent(limiter: RateLimiter) -> None:
    for _ in range(2):
        limiter.hit("other", "a")
    assert not limiter.hit("other", "a").allowed
    assert limiter.hit("intake", "a").allowed


def test_peek_never_consumes(limiter: RateLimiter) -> None:
    for _ in range(5):
        assert limiter.peek("other", "a").allowed
    assert limiter.hit("other", "a").allowed
    assert limiter.hit("other", "a").allowed
    peeked = limiter.peek("other", "a")
    assert not peeked.allowed
    assert 1 <= peeked.retry_after_s <= 60


def test_an_unknown_bucket_is_a_programming_error(limiter: RateLimiter) -> None:
    with pytest.raises(KeyError):
        limiter.hit("nope", "a")


def test_add_bucket_registers_a_new_limit(limiter: RateLimiter) -> None:
    limiter.add_bucket("login", 1)
    assert limiter.hit("login", "a").allowed
    assert not limiter.hit("login", "a").allowed


def test_a_limit_must_be_positive() -> None:
    with pytest.raises(ValueError):
        RateLimiter({"x": 0})
