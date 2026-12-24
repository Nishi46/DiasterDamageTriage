"""StreamHub lifecycle (task 21): one background loop, queue.stats caching and change
detection, surviving database errors, stopping when idle, and closing every subscriber."""

import asyncio
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.domain.enums import ExtractionPauseReason
from app.domain.queue_status import QueueStatus
from app.repositories.incident_event_repository import IncidentEventFeed
from app.stream.hub import (
    INCIDENT_UPDATED,
    QUEUE_STATS,
    StreamHub,
    StreamMessage,
    Subscriber,
    SubscriberClosed,
    queue_stats_message,
)
from tests.factories import make_event, make_incident
from tests.stream_helpers import FAST, T0, FakeFeed, FakeStatus, run, status

WAIT_S = 2.0


async def _eventually(check: Callable[[], bool]) -> None:
    async with asyncio.timeout(WAIT_S):
        while not check():
            await asyncio.sleep(0.005)


async def _next(subscriber: Subscriber, event: str) -> StreamMessage:
    async with asyncio.timeout(WAIT_S):
        while True:
            message = await subscriber.receive(timeout=WAIT_S)
            if message is not None and message.event == event:
                return message


def test_two_subscribers_share_one_background_task() -> None:
    async def scenario() -> None:
        hub = StreamHub(feed=FakeFeed(), status=FakeStatus(), settings=FAST)
        await hub.subscribe()
        first_task = hub.loop_task
        await hub.subscribe()

        assert first_task is not None
        assert hub.loop_task is first_task
        assert sum(1 for t in asyncio.all_tasks() if t is first_task) == 1
        await hub.aclose()

    run(scenario)


def test_a_new_subscriber_gets_queue_stats_first() -> None:
    async def scenario() -> None:
        statuses = FakeStatus(value=status(pending=3))
        hub = StreamHub(feed=FakeFeed(), status=statuses, settings=FAST)
        first = await hub.subscribe()
        await asyncio.sleep(FAST.stats_interval_s * 3)
        second = await hub.subscribe()

        for subscriber in (first, second):
            message = subscriber.receive_nowait()
            assert message == queue_stats_message(status(pending=3))
        await hub.aclose()

    run(scenario)


def test_unchanged_stats_are_not_resent_and_changed_ones_are() -> None:
    async def scenario() -> None:
        statuses = FakeStatus(value=status(pending=1))
        hub = StreamHub(feed=FakeFeed(), status=statuses, settings=FAST)
        subscriber = await hub.subscribe()
        assert subscriber.receive_nowait() == queue_stats_message(status(pending=1))

        await _eventually(lambda: statuses.calls >= 4)
        assert subscriber.receive_nowait() is None

        statuses.value = status(pending=2)
        assert await _next(subscriber, QUEUE_STATS) == queue_stats_message(status(pending=2))
        await hub.aclose()

    run(scenario)


def test_queue_stats_payload_carries_the_pause_reason() -> None:
    paused = QueueStatus(
        pending=3,
        processing=1,
        done=120,
        failed=2,
        extraction_paused=True,
        reason=ExtractionPauseReason.DAILY_BUDGET,
        resumes_at=T0,
    )

    assert queue_stats_message(paused).data == {
        "pending": 3,
        "processing": 1,
        "done": 120,
        "failed": 2,
        "extraction_paused": True,
        "reason": "daily_budget",
        "resumes_at": "2026-12-22T14:00:00Z",
    }
    assert queue_stats_message(status()).data["reason"] is None
    assert queue_stats_message(status()).data["resumes_at"] is None


def test_database_errors_do_not_stop_later_ticks(caplog: pytest.LogCaptureFixture) -> None:
    async def scenario() -> None:
        feed = FakeFeed()
        statuses = FakeStatus()
        hub = StreamHub(feed=feed, status=statuses, settings=FAST)
        subscriber = await hub.subscribe()
        subscriber.receive_nowait()
        feed.fail_next = 3
        statuses.fail_next = 3
        event = feed.add(at=T0)

        message = await _next(subscriber, INCIDENT_UPDATED)

        assert message.data == {"incident_id": str(event.incident_id)}
        statuses.value = status(pending=9)
        assert (await _next(subscriber, QUEUE_STATS)).data["pending"] == 9
        assert hub.loop_task is not None and not hub.loop_task.done()
        await hub.aclose()

    run(scenario)
    assert "Stream poll failed" in caplog.text


def test_the_loop_stops_when_the_last_subscriber_leaves_and_restarts_later() -> None:
    async def scenario() -> None:
        feed = FakeFeed()
        hub = StreamHub(feed=feed, status=FakeStatus(), settings=FAST)
        first = await hub.subscribe()
        task = hub.loop_task
        assert task is not None

        hub.unsubscribe(first)
        await _eventually(task.done)
        reads = feed.reads
        await asyncio.sleep(FAST.poll_interval_s * 5)
        assert feed.reads == reads
        assert hub.loop_task is None

        again = await hub.subscribe()
        assert hub.loop_task is not None and hub.loop_task is not task
        event = feed.add(at=T0 + timedelta(seconds=1))
        message = await _next(again, INCIDENT_UPDATED)
        assert message.data == {"incident_id": str(event.incident_id)}
        await hub.aclose()
        assert again.closed

    run(scenario)


def test_aclose_ends_every_subscriber_iterator() -> None:
    async def scenario() -> None:
        hub = StreamHub(feed=FakeFeed(), status=FakeStatus(), settings=FAST)
        subscribers = [await hub.subscribe() for _ in range(2)]
        loop_task = hub.loop_task

        async def consume(subscriber: Subscriber) -> int:
            return len([message async for message in subscriber])

        consumers = [asyncio.create_task(consume(s)) for s in subscribers]
        await asyncio.sleep(FAST.poll_interval_s * 2)
        await hub.aclose()

        async with asyncio.timeout(WAIT_S):
            counts = await asyncio.gather(*consumers)
        assert counts == [1, 1]  # the queue.stats each got on subscribe
        assert loop_task is not None and loop_task.done()
        with pytest.raises(SubscriberClosed):
            await subscribers[0].receive(timeout=0.01)

    run(scenario)


def test_subscribing_after_close_gets_a_closed_subscriber() -> None:
    async def scenario() -> None:
        hub = StreamHub(feed=FakeFeed(), status=FakeStatus(), settings=FAST)
        hub.close()

        subscriber = await hub.subscribe()

        assert subscriber.closed
        assert hub.loop_task is None

    run(scenario)


def test_background_loop_against_postgres(session_factory: sessionmaker[Session]) -> None:
    async def scenario() -> None:
        hub = StreamHub(
            feed=IncidentEventFeed(session_factory),
            status=FakeStatus(),
            settings=replace(FAST, poll_interval_s=0.05),
        )
        subscriber = await hub.subscribe()
        with session_factory() as session:
            incident = make_incident()
            session.add(incident)
            session.flush()
            session.add(make_event(incident.id))
            session.commit()

        message = await _next(subscriber, INCIDENT_UPDATED)

        assert message.data == {"incident_id": str(incident.id)}
        await hub.aclose()

    run(scenario)


class BlockingFeed(FakeFeed):
    """`now()` waits until released, so a test can act while `_start` is mid-read."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def now(self) -> datetime:
        self.entered.set()
        self.release.wait(WAIT_S)
        return super().now()


def test_closing_while_the_first_subscriber_starts_the_loop_starts_no_task() -> None:
    async def scenario() -> None:
        feed = BlockingFeed()
        hub = StreamHub(feed=feed, status=FakeStatus(), settings=FAST)
        subscribing = asyncio.create_task(hub.subscribe())
        async with asyncio.timeout(WAIT_S):
            while not feed.entered.is_set():
                await asyncio.sleep(0.005)

        hub.close()
        feed.release.set()
        async with asyncio.timeout(WAIT_S):
            subscriber = await subscribing

        assert subscriber.closed
        assert hub.loop_task is None
        assert hub.subscriber_count == 0
        stray = [t for t in asyncio.all_tasks() if t.get_name() == "stream-hub"]
        assert stray == []

    run(scenario)
