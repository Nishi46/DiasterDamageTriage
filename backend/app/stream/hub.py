"""One shared poller per API process feeding every `/stream` connection (Feature 4).

The worker is another process, so updates come from the database: the hub reads
`incident_events` behind a cursor once per tick, however many dispatchers are connected,
and puts one `incident.updated` per changed incident into each subscriber's bounded
buffer. A subscriber that falls a full buffer behind is closed; its client reconnects and
refetches, which is cheaper than holding an unbounded backlog.

Everything here runs on the event loop except the two database reads, which go to a
worker thread. The loop starts with the first subscriber and stops with the last, so an
idle API process doesn't poll.
"""

import asyncio
import logging
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Any, Final, Protocol, Self

import anyio

from app.config import Settings
from app.domain.queue_status import QueueStatus
from app.domain.stream import IncidentEventRef

logger = logging.getLogger(__name__)

INCIDENT_UPDATED: Final = "incident.updated"
QUEUE_STATS: Final = "queue.stats"
# How many seen event IDs the hub remembers, as a multiple of the batch limit.
SEEN_IDS_PER_BATCH: Final = 4


class EventFeed(Protocol):
    def now(self) -> datetime: ...

    def after(
        self,
        cursor: datetime,
        *,
        lookback_s: float,
        limit: int,
        exclude: Collection[uuid.UUID],
    ) -> list[IncidentEventRef]: ...


StatusSource = Callable[[], QueueStatus]


@dataclass(frozen=True, slots=True)
class HubSettings:
    poll_interval_s: float
    lookback_s: float
    batch_limit: int
    buffer_size: int
    stats_interval_s: float

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        return cls(
            poll_interval_s=settings.stream_poll_interval_s,
            lookback_s=settings.stream_lookback_s,
            batch_limit=settings.stream_batch_limit,
            buffer_size=settings.stream_buffer_size,
            stats_interval_s=settings.stream_stats_interval_s,
        )


@dataclass(frozen=True, slots=True)
class StreamMessage:
    event: str
    data: dict[str, Any]
    id: str | None = None


def _utc_z(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _iso_z(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def incident_updated_message(newest: IncidentEventRef) -> StreamMessage:
    return StreamMessage(
        event=INCIDENT_UPDATED,
        data={"incident_id": str(newest.incident_id)},
        id=f"{_utc_z(newest.created_at)}|{newest.id}",
    )


def queue_stats_message(status: QueueStatus) -> StreamMessage:
    return StreamMessage(
        event=QUEUE_STATS,
        data={
            "pending": status.pending,
            "processing": status.processing,
            "done": status.done,
            "failed": status.failed,
            "extraction_paused": status.extraction_paused,
            "reason": status.reason.value if status.reason is not None else None,
            "resumes_at": _iso_z(status.resumes_at) if status.resumes_at is not None else None,
        },
    )


class SubscriberClosed(Exception):
    """The hub closed this subscriber: it overflowed, or the app is shutting down."""


_CLOSED: Final = object()


class Subscriber:
    def __init__(self, buffer_size: int) -> None:
        self._queue: asyncio.Queue[object] = asyncio.Queue(maxsize=buffer_size)
        self.closed = False
        self.overflowed = False

    async def receive(self, timeout: float) -> StreamMessage | None:
        """The next message, or None after `timeout` seconds of silence (time for a ping).
        Raises SubscriberClosed once the hub has closed this subscriber."""
        try:
            item = await asyncio.wait_for(self._queue.get(), timeout)
        except TimeoutError:
            return None
        return self._unwrap(item)

    def receive_nowait(self) -> StreamMessage | None:
        try:
            item = self._queue.get_nowait()
        except asyncio.QueueEmpty:
            return None
        return self._unwrap(item)

    def __aiter__(self) -> AsyncIterator[StreamMessage]:
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[StreamMessage]:
        while True:
            try:
                yield self._unwrap(await self._queue.get())
            except SubscriberClosed:
                return

    def _unwrap(self, item: object) -> StreamMessage:
        if item is _CLOSED:
            # Leave the marker for any later read, so every reader sees the close.
            self._queue.put_nowait(_CLOSED)
            raise SubscriberClosed
        assert isinstance(item, StreamMessage)
        return item

    def offer(self, message: StreamMessage) -> bool:
        """False when the buffer is full."""
        if self.closed:
            return True
        try:
            self._queue.put_nowait(message)
        except asyncio.QueueFull:
            return False
        return True

    def close(self, *, overflowed: bool = False) -> None:
        if self.closed:
            return
        self.closed = True
        self.overflowed = overflowed
        # Undelivered messages are dropped: the client refetches when it reconnects.
        while not self._queue.empty():
            self._queue.get_nowait()
        self._queue.put_nowait(_CLOSED)


class StreamHub:
    def __init__(self, *, feed: EventFeed, status: StatusSource, settings: HubSettings) -> None:
        self._feed = feed
        self._status = status
        self._settings = settings
        self._subscribers: set[Subscriber] = set()
        # `/stream` responses holding a slot, counted from before they subscribe until
        # their response has finished, so the cap also covers ones still starting.
        self._open_streams = 0
        self._start_lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._closed = False
        # Bumped on every start and stop, so a cancelled loop's late result is dropped.
        self._generation = 0
        self._cursor: datetime | None = None
        self._seen: OrderedDict[uuid.UUID, None] = OrderedDict()
        self._stats: QueueStatus | None = None

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    @property
    def loop_task(self) -> asyncio.Task[None] | None:
        return self._task

    @property
    def open_streams(self) -> int:
        return self._open_streams

    def reserve_stream(self, limit: int) -> bool:
        """Take one of `limit` stream slots; False when all are taken. Runs on the loop with
        no await, so two requests can't both take the last slot."""
        if self._open_streams >= limit:
            return False
        self._open_streams += 1
        return True

    def release_stream(self) -> None:
        self._open_streams = max(self._open_streams - 1, 0)

    async def subscribe(self) -> Subscriber:
        subscriber = Subscriber(self._settings.buffer_size)
        if self._closed:
            subscriber.close()
            return subscriber
        async with self._start_lock:
            if self._task is None:
                await self._start()
        if self._closed:  # closed while the first read was in flight
            subscriber.close()
            return subscriber
        if self._stats is not None:
            subscriber.offer(queue_stats_message(self._stats))
        self._subscribers.add(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: Subscriber) -> None:
        self._subscribers.discard(subscriber)
        if not self._subscribers:
            self._stop()

    async def poll_once(self) -> None:
        cursor = self._cursor
        if cursor is None:
            return
        generation = self._generation
        # Built here on the loop: the thread must not iterate a dict the loop may change.
        read = partial(
            self._feed.after,
            cursor,
            lookback_s=self._settings.lookback_s,
            limit=self._settings.batch_limit,
            exclude=tuple(self._seen),
        )
        rows = await anyio.to_thread.run_sync(read)
        if generation != self._generation:
            return
        newest_by_incident: dict[uuid.UUID, IncidentEventRef] = {}
        for row in rows:
            if row.id in self._seen:
                continue
            self._remember(row.id)
            # Rows come oldest first, so the last one kept per incident is its newest.
            newest_by_incident[row.incident_id] = row
            cursor = max(cursor, row.created_at)
        self._cursor = cursor
        for newest in newest_by_incident.values():
            self._broadcast(incident_updated_message(newest))

    async def refresh_stats(self) -> None:
        generation = self._generation
        status = await anyio.to_thread.run_sync(self._status)
        if generation != self._generation or status == self._stats:
            return
        self._stats = status
        self._broadcast(queue_stats_message(status))

    def close(self) -> None:
        """End every subscriber and refuse new ones. Safe to call from a signal handler
        scheduled on the loop; `aclose` also waits for the loop task to finish."""
        self._closed = True
        for subscriber in list(self._subscribers):
            subscriber.close()
        self._subscribers.clear()
        self._stop()

    async def aclose(self) -> None:
        task = self._task
        self.close()
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)

    async def _start(self) -> None:
        settings = self._settings
        cursor = await anyio.to_thread.run_sync(self._feed.now)
        # Events already committed inside the lookback window happened before this
        # subscriber connected; its client fetches them, so mark them seen.
        already = await anyio.to_thread.run_sync(
            partial(
                self._feed.after,
                cursor,
                lookback_s=settings.lookback_s,
                limit=settings.batch_limit,
                exclude=(),
            )
        )
        self._generation += 1
        self._seen.clear()
        for row in already:
            self._remember(row.id)
        self._cursor = cursor
        self._stats = None
        try:
            self._stats = await anyio.to_thread.run_sync(self._status)
        except Exception:
            logger.exception("Stream queue stats failed; retrying next tick")
        if self._closed:
            # Closed during one of the reads above: a loop started now would never stop.
            return
        self._task = asyncio.create_task(self._run(self._generation), name="stream-hub")

    def _stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
        self._task = None
        self._generation += 1
        self._cursor = None

    async def _run(self, generation: int) -> None:
        loop = asyncio.get_running_loop()
        next_stats = loop.time() + self._settings.stats_interval_s
        while generation == self._generation:
            await asyncio.sleep(self._settings.poll_interval_s)
            try:
                await self.poll_once()
            except Exception:
                logger.exception("Stream poll failed; retrying next tick")
            if loop.time() >= next_stats:
                next_stats = loop.time() + self._settings.stats_interval_s
                try:
                    await self.refresh_stats()
                except Exception:
                    logger.exception("Stream queue stats failed; retrying next tick")

    def _remember(self, event_id: uuid.UUID) -> None:
        self._seen[event_id] = None
        while len(self._seen) > self._settings.batch_limit * SEEN_IDS_PER_BATCH:
            self._seen.popitem(last=False)

    def _broadcast(self, message: StreamMessage) -> None:
        for subscriber in list(self._subscribers):
            if not subscriber.offer(message):
                logger.info("Stream subscriber fell behind; closing it so it refetches")
                subscriber.close(overflowed=True)
                self._subscribers.discard(subscriber)
