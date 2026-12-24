"""StreamHub core (task 20): poll_once, grouping, dedupe, lookback, buffers. No background loop:
the loop never ticks inside these tests because they never await long enough."""

import uuid
from dataclasses import replace
from datetime import timedelta

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.repositories.incident_event_repository import IncidentEventFeed
from app.stream.hub import INCIDENT_UPDATED, EventFeed, StreamHub, StreamMessage, Subscriber
from tests.factories import make_event, make_incident
from tests.stream_helpers import FAST, T0, FakeFeed, FakeStatus, run

# Long intervals: only explicit poll_once calls read events here.
SLOW = replace(FAST, poll_interval_s=60, stats_interval_s=60)


def _hub(feed: EventFeed, *, batch_limit: int = 100, buffer_size: int = 100) -> StreamHub:
    settings = replace(SLOW, batch_limit=batch_limit, buffer_size=buffer_size)
    return StreamHub(feed=feed, status=FakeStatus(), settings=settings)


def _drain(subscriber: Subscriber) -> list[StreamMessage]:
    messages = []
    while (message := subscriber.receive_nowait()) is not None:
        messages.append(message)
    return messages


def _updates(subscriber: Subscriber) -> list[StreamMessage]:
    return [m for m in _drain(subscriber) if m.event == INCIDENT_UPDATED]


def test_many_events_for_one_incident_become_one_message() -> None:
    async def scenario() -> None:
        feed = FakeFeed()
        hub = _hub(feed)
        subscriber = await hub.subscribe()
        incident_id = uuid.uuid4()
        events = [feed.add(incident_id, at=T0 + timedelta(milliseconds=i)) for i in range(100)]

        await hub.poll_once()

        updates = _updates(subscriber)
        newest = events[-1]
        assert updates == [
            StreamMessage(
                event=INCIDENT_UPDATED,
                data={"incident_id": str(incident_id)},
                id=f"{newest.created_at.strftime('%Y-%m-%dT%H:%M:%S.%fZ')}|{newest.id}",
            )
        ]
        await hub.aclose()

    run(scenario)


def test_each_incident_gets_its_own_message() -> None:
    async def scenario() -> None:
        feed = FakeFeed()
        hub = _hub(feed)
        subscriber = await hub.subscribe()
        first, second = uuid.uuid4(), uuid.uuid4()
        feed.add(first, at=T0 + timedelta(seconds=1))
        feed.add(second, at=T0 + timedelta(seconds=2))
        feed.add(first, at=T0 + timedelta(seconds=3))

        await hub.poll_once()

        ids = [m.data["incident_id"] for m in _updates(subscriber)]
        assert sorted(ids) == sorted([str(first), str(second)])
        await hub.aclose()

    run(scenario)


def test_events_committed_before_the_first_subscribe_are_not_sent() -> None:
    async def scenario() -> None:
        feed = FakeFeed()
        feed.add(at=T0 - timedelta(seconds=1))  # inside the lookback, but already there
        feed.add(at=T0 - timedelta(minutes=5))
        hub = _hub(feed)
        subscriber = await hub.subscribe()

        await hub.poll_once()

        assert _updates(subscriber) == []
        await hub.aclose()

    run(scenario)


def test_a_late_commit_behind_the_cursor_is_still_delivered() -> None:
    async def scenario() -> None:
        feed = FakeFeed()
        hub = _hub(feed)
        subscriber = await hub.subscribe()
        feed.add(at=T0 + timedelta(seconds=10))
        await hub.poll_once()
        _drain(subscriber)

        # Started before the event above, committed after the cursor moved past it.
        late = feed.add(at=T0 + timedelta(seconds=7))
        await hub.poll_once()

        assert [m.data["incident_id"] for m in _updates(subscriber)] == [str(late.incident_id)]
        await hub.aclose()

    run(scenario)


def test_the_same_event_is_never_delivered_twice() -> None:
    async def scenario() -> None:
        feed = FakeFeed()
        hub = _hub(feed)
        subscriber = await hub.subscribe()
        feed.add(at=T0 + timedelta(seconds=1))

        await hub.poll_once()
        await hub.poll_once()
        await hub.poll_once()

        assert len(_updates(subscriber)) == 1
        await hub.aclose()

    run(scenario)


def test_a_window_with_more_events_than_the_batch_limit_still_moves_on() -> None:
    async def scenario() -> None:
        feed = FakeFeed()
        hub = _hub(feed, batch_limit=2)
        subscriber = await hub.subscribe()
        incidents = [feed.add(at=T0 + timedelta(milliseconds=i)).incident_id for i in range(5)]

        for _ in range(3):
            await hub.poll_once()

        delivered = [m.data["incident_id"] for m in _updates(subscriber)]
        assert delivered == [str(i) for i in incidents]
        await hub.aclose()

    run(scenario)


def test_a_full_buffer_overflows_and_closes_only_that_subscriber() -> None:
    async def scenario() -> None:
        feed = FakeFeed()
        hub = _hub(feed, buffer_size=2)
        slow = await hub.subscribe()
        fast = await hub.subscribe()
        received: list[StreamMessage] = []

        for i in range(3):
            feed.add(at=T0 + timedelta(seconds=i + 1))
            await hub.poll_once()
            received += _updates(fast)

        assert len(received) == 3
        assert slow.overflowed and slow.closed
        assert not fast.closed
        assert hub.subscriber_count == 1
        await hub.aclose()

    run(scenario)


def test_two_subscribers_share_one_query_per_poll(
    db_engine: Engine, session_factory: sessionmaker[Session]
) -> None:
    statements: list[str] = []

    def count(conn: object, cursor: object, statement: str, *args: object) -> None:
        statements.append(statement)

    async def scenario() -> None:
        hub = _hub(IncidentEventFeed(session_factory))
        first = await hub.subscribe()
        second = await hub.subscribe()
        with session_factory() as session:
            incident = make_incident()
            session.add(incident)
            session.flush()
            session.add(make_event(incident.id))
            session.commit()

        event.listen(db_engine, "before_cursor_execute", count)
        try:
            await hub.poll_once()
        finally:
            event.remove(db_engine, "before_cursor_execute", count)

        assert len(statements) == 1
        assert "incident_events" in statements[0]
        assert [m.data["incident_id"] for m in _updates(first)] == [str(incident.id)]
        assert [m.data["incident_id"] for m in _updates(second)] == [str(incident.id)]
        await hub.aclose()

    run(scenario)


def test_hub_against_postgres_starts_at_the_database_clock(
    session_factory: sessionmaker[Session],
) -> None:
    async def scenario() -> None:
        with session_factory() as session:
            incident = make_incident()
            session.add(incident)
            session.flush()
            session.add(make_event(incident.id))
            session.commit()
        hub = _hub(IncidentEventFeed(session_factory))
        subscriber = await hub.subscribe()

        await hub.poll_once()

        assert _updates(subscriber) == []
        await hub.aclose()

    run(scenario)
