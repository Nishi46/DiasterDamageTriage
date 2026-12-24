"""The fixed ranking order and Feature 9's top-k eval hook. Pure.

The order matches the list query (`incident_read_repository._order_by`, contract R3):
priority descending with NULL last, then the oldest active report's `received_at`, then `id`.
`tests/test_priority_ordering.py` checks that the two agree.
"""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

DEFAULT_TOP_K: Final = 10


@dataclass(frozen=True, slots=True)
class RankKey:
    incident_id: uuid.UUID
    priority: int | None
    oldest_received_at: datetime | None


# Stands in for a NULL `received_at`; the flag before it already sorts NULL last.
_NO_TIME: Final = datetime.min.replace(tzinfo=UTC)


def rank(keys: Sequence[RankKey]) -> list[uuid.UUID]:
    def sort_key(k: RankKey) -> tuple[bool, int, bool, datetime, uuid.UUID]:
        return (
            k.priority is None,
            -(k.priority or 0),
            k.oldest_received_at is None,
            k.oldest_received_at or _NO_TIME,
            k.incident_id,  # UUIDs compare as Postgres does, byte by byte
        )

    return [k.incident_id for k in sorted(keys, key=sort_key)]


def urgent_in_top_k(
    ranked: Sequence[uuid.UUID], urgent_ids: Collection[uuid.UUID], k: int = DEFAULT_TOP_K
) -> int:
    return sum(1 for incident_id in ranked[:k] if incident_id in urgent_ids)
