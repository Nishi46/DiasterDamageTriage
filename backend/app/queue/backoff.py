import math

from app.config import Settings


def backoff(attempt: int, settings: Settings) -> float:
    """Seconds before retrying after `attempt` failed tries: base * 2^(attempt - 1), capped."""
    if attempt < 1:
        raise ValueError(f"attempt must be at least 1, got {attempt}")
    base = settings.queue_backoff_base_s
    cap = settings.queue_backoff_max_s
    # Compare exponents first so huge attempt counts can't overflow a float.
    if attempt - 1 >= math.log2(cap / base):
        return cap
    return float(base * 2 ** (attempt - 1))
