"""In-memory moving-window rate limits, one bucket per use (intake, status polling, login...).

Per process: correct only with one API worker (see the intake plan's Risks).
"""

import math
import time
from collections.abc import Mapping
from dataclasses import dataclass

from limits import RateLimitItemPerMinute
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter


@dataclass(frozen=True, slots=True)
class RateDecision:
    allowed: bool
    retry_after_s: int


class RateLimiter:
    def __init__(self, per_minute: Mapping[str, int]) -> None:
        self._limiter = MovingWindowRateLimiter(MemoryStorage())
        self._items: dict[str, RateLimitItemPerMinute] = {}
        for bucket, limit in per_minute.items():
            self.add_bucket(bucket, limit)

    def add_bucket(self, bucket: str, per_minute: int) -> None:
        if per_minute < 1:
            raise ValueError(f"Rate limit for {bucket!r} must be at least 1 per minute")
        self._items[bucket] = RateLimitItemPerMinute(per_minute, namespace=bucket)

    def hit(self, bucket: str, key: str) -> RateDecision:
        """Count one request; refused requests are not counted."""
        item = self._items[bucket]
        if self._limiter.hit(item, key):
            return RateDecision(allowed=True, retry_after_s=0)
        return RateDecision(allowed=False, retry_after_s=self._retry_after(item, key))

    def peek(self, bucket: str, key: str) -> RateDecision:
        """Would a hit be allowed? Never counts."""
        item = self._items[bucket]
        if self._limiter.test(item, key):
            return RateDecision(allowed=True, retry_after_s=0)
        return RateDecision(allowed=False, retry_after_s=self._retry_after(item, key))

    def _retry_after(self, item: RateLimitItemPerMinute, key: str) -> int:
        reset_at = self._limiter.get_window_stats(item, key).reset_time
        return max(1, math.ceil(reset_at - time.time()))
