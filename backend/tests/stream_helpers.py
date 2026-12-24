"""Shared pieces for the stream hub and `/stream` tests."""

import asyncio
import uuid
from collections.abc import Callable, Collection, Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.domain.queue_status import QueueStatus
from app.domain.stream import IncidentEventRef
from app.stream.hub import HubSettings

T0 = datetime(2026, 12, 22, 14, 0, tzinfo=UTC)

FAST = HubSettings(
    poll_interval_s=0.02,
    lookback_s=5,
    batch_limit=100,
    buffer_size=100,
    stats_interval_s=0.02,
)


def run[T](coroutine_fn: Callable[[], Coroutine[Any, Any, T]]) -> T:
    return asyncio.run(coroutine_fn())


def status(pending: int = 0) -> QueueStatus:
    return QueueStatus(
        pending=pending,
        processing=0,
        done=0,
        failed=0,
        extraction_paused=False,
        reason=None,
        resumes_at=None,
    )


@dataclass
class FakeFeed:
    """Behaves like IncidentEventFeed over an in-memory list of events."""

    now_value: datetime = T0
    events: list[IncidentEventRef] = field(default_factory=list)
    reads: int = 0
    fail_next: int = 0

    def add(self, incident_id: uuid.UUID | None = None, *, at: datetime) -> IncidentEventRef:
        event = IncidentEventRef(
            incident_id=incident_id or uuid.uuid4(), created_at=at, id=uuid.uuid4()
        )
        self.events.append(event)
        return event

    def now(self) -> datetime:
        return self.now_value

    def after(
        self,
        cursor: datetime,
        *,
        lookback_s: float,
        limit: int,
        exclude: Collection[uuid.UUID],
    ) -> list[IncidentEventRef]:
        self.reads += 1
        if self.fail_next:
            self.fail_next -= 1
            raise RuntimeError("database went away")
        start = cursor - timedelta(seconds=lookback_s)
        found = sorted(
            (e for e in self.events if e.created_at > start and e.id not in set(exclude)),
            key=lambda e: (e.created_at, e.id),
        )
        return found[:limit]


@dataclass
class FakeStatus:
    value: QueueStatus = field(default_factory=status)
    calls: int = 0
    fail_next: int = 0

    def __call__(self) -> QueueStatus:
        self.calls += 1
        if self.fail_next:
            self.fail_next -= 1
            raise RuntimeError("database went away")
        return self.value
