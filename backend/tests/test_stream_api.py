"""`GET /stream` (task 23). The 401 case uses TestClient; everything else runs a real
uvicorn server in a thread, because TestClient can't read an endless response."""

import asyncio
import contextlib
import json
import signal
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from types import FrameType

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker
from starlette.requests import ClientDisconnect
from starlette.types import Message

from app.api.deps import SESSION_COOKIE_NAME, build_stream_hub, get_clock
from app.config import Settings, get_settings
from app.db.session import get_session
from app.main import create_app
from app.security.session_token import SessionTokens
from app.stream.hub import StreamHub
from app.stream.shutdown import close_on_exit_signals
from tests.factories import make_event, make_incident
from tests.stream_helpers import FAST, FakeFeed, FakeStatus

SECRET = "t" * 32
STREAM = "/api/v1/stream"
POLL_S = 0.1
HEARTBEAT_S = 0.2
# Thread hand-offs and a fresh database connection on a busy laptop.
SLACK_S = 0.5
# A live update should arrive within two polls; this only catches one that never comes.
UPDATE_BOUND_S = 2.0
READ_TIMEOUT_S = 3.0
STARTUP_TIMEOUT_S = 5.0
# Pings keep httpx's read timeout from firing, so every read loop below has its own deadline.
STREAM_DEADLINE_S = 5.0
MAX_STREAMS = 2
SESSION_TTL = timedelta(hours=12)
QUEUE_STATS_KEYS = {
    "pending",
    "processing",
    "done",
    "failed",
    "extraction_paused",
    "reason",
    "resumes_at",
}


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        dispatcher_password=SecretStr("pw"),
        session_secret=SecretStr(SECRET),
        stream_poll_interval_s=POLL_S,
        stream_stats_interval_s=POLL_S,
        stream_heartbeat_s=HEARTBEAT_S,
        stream_retry_ms=3000,
        stream_max_subscribers=MAX_STREAMS,
    )


def _cookie(issued_at: datetime | None = None) -> str:
    tokens = SessionTokens(secret=SECRET, ttl=SESSION_TTL)
    return tokens.sign("Sam", issued_at or datetime.now(UTC))


@dataclass
class ShiftableClock:
    """The real time plus `offset`, so a test can move the stream's clock past expiry."""

    offset: timedelta = timedelta(0)

    def __call__(self) -> datetime:
        return datetime.now(UTC) + self.offset


def _app(
    settings: Settings,
    session_factory: sessionmaker[Session],
    hub: StreamHub,
    clock: ShiftableClock | None = None,
) -> FastAPI:
    app = create_app(settings, stream_hub=hub)
    if clock is not None:
        app.dependency_overrides[get_clock] = lambda: clock

    def override_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    return app


@pytest.mark.parametrize("cookie", [None, "garbage", "expired"])
def test_without_a_valid_session_the_stream_is_401(
    session_factory: sessionmaker[Session], cookie: str | None
) -> None:
    settings = _settings()
    hub = build_stream_hub(settings, session_factory)
    client = TestClient(_app(settings, session_factory, hub))
    if cookie == "expired":
        cookie = _cookie(datetime.now(UTC) - timedelta(hours=13))
    if cookie is not None:
        client.cookies.set(SESSION_COOKIE_NAME, cookie)

    response = client.get(STREAM)

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    # Refused before a slot is taken.
    assert hub.open_streams == 0
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


def test_the_lifespan_closes_the_hub(session_factory: sessionmaker[Session]) -> None:
    hub = StreamHub(feed=FakeFeed(), status=FakeStatus(), settings=FAST)

    with TestClient(_app(_settings(), session_factory, hub)) as client:
        assert client.app.state.stream_hub is hub  # type: ignore[attr-defined]
        assert not hub.closed

    assert hub.closed


@dataclass
class LiveServer:
    base_url: str
    hub: StreamHub
    server: uvicorn.Server
    thread: threading.Thread
    clock: ShiftableClock

    def stream(self, client: httpx.Client) -> AbstractContextManager[httpx.Response]:
        return client.stream("GET", f"{self.base_url}{STREAM}")


@pytest.fixture
def live(session_factory: sessionmaker[Session]) -> Iterator[LiveServer]:
    settings = _settings()
    hub = build_stream_hub(settings, session_factory)
    clock = ShiftableClock()
    app = _app(settings, session_factory, hub, clock)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    config = uvicorn.Config(app, log_level="warning", lifespan="on", timeout_graceful_shutdown=2)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while not server.started:
        assert time.monotonic() < deadline, "uvicorn didn't start"
        time.sleep(0.01)
    yield LiveServer(f"http://127.0.0.1:{port}", hub, server, thread, clock)
    server.should_exit = True
    thread.join(STARTUP_TIMEOUT_S)
    sock.close()


def _client() -> httpx.Client:
    client = httpx.Client(timeout=httpx.Timeout(READ_TIMEOUT_S))
    client.cookies.set(SESSION_COOKIE_NAME, _cookie())
    return client


def _frames(response: httpx.Response) -> Iterator[str]:
    buffer = ""
    for chunk in response.iter_text():
        buffer += chunk
        while "\n\n" in buffer:
            frame, buffer = buffer.split("\n\n", 1)
            yield frame


def _within(frames: Iterator[str], seconds: float = STREAM_DEADLINE_S) -> Iterator[str]:
    """`frames` until the stream ends, failing (not hanging) if it's still open after
    `seconds`. Pings arrive every HEARTBEAT_S, so the check runs at least that often."""
    deadline = time.monotonic() + seconds
    for frame in frames:
        yield frame
        assert time.monotonic() < deadline, f"stream still open after {seconds} s"


def _fields(frame: str) -> dict[str, str]:
    return dict(line.split(": ", 1) for line in frame.split("\n"))


def _insert_event(session_factory: sessionmaker[Session]) -> str:
    with session_factory() as session:
        incident = make_incident()
        session.add(incident)
        session.flush()
        session.add(make_event(incident.id))
        session.commit()
        return str(incident.id)


def test_stream_frames_headers_and_a_live_update(
    live: LiveServer, session_factory: sessionmaker[Session]
) -> None:
    with _client() as client, live.stream(client) as response:
        assert response.status_code == HTTPStatus.OK
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache"
        assert response.headers["x-accel-buffering"] == "no"
        frames = _frames(response)

        assert next(frames) == "retry: 3000"
        stats = _fields(next(frames))
        assert stats["event"] == "queue.stats"
        assert set(json.loads(stats["data"])) == QUEUE_STATS_KEYS

        incident_id = _insert_event(session_factory)
        inserted = time.monotonic()
        frame = next(f for f in _within(frames) if f.startswith("event: incident.updated"))
        elapsed = time.monotonic() - inserted

        update = _fields(frame)
        assert json.loads(update["data"]) == {"incident_id": incident_id}
        assert "|" in update["id"]
        assert elapsed < UPDATE_BOUND_S


def test_silence_is_filled_with_pings(live: LiveServer) -> None:
    with _client() as client, live.stream(client) as response:
        frames = _frames(response)
        next(frames)
        next(frames)

        started = time.monotonic()
        assert next(frames) == ": ping"
        assert time.monotonic() - started < HEARTBEAT_S + SLACK_S


def _wait_for(check: Callable[[], bool], timeout: float = READ_TIMEOUT_S) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def test_a_client_disconnect_unsubscribes(live: LiveServer) -> None:
    with _client() as client:
        with live.stream(client) as response:
            frames = _frames(response)
            next(frames)
            next(frames)
            assert live.hub.subscriber_count == 1

        _wait_for(lambda: live.hub.subscriber_count == 0)
        _wait_for(lambda: live.hub.loop_task is None)


def test_closing_the_hub_ends_open_streams_so_shutdown_is_quick(live: LiveServer) -> None:
    with _client() as client, live.stream(client) as response:
        frames = _frames(response)
        next(frames)
        next(frames)
        task = live.hub.loop_task
        assert task is not None

        # What the exit-signal hook does when uvicorn is told to stop.
        task.get_loop().call_soon_threadsafe(live.hub.close)
        remaining = list(_within(frames))

    assert all(frame == ": ping" or "queue.stats" in frame for frame in remaining)
    started = time.monotonic()
    live.server.should_exit = True
    live.thread.join(READ_TIMEOUT_S)
    assert not live.thread.is_alive()
    assert time.monotonic() - started < 1


def test_exit_signal_hook_closes_the_hub_and_calls_the_server_handler() -> None:
    calls: list[int] = []

    def server_handler(sig: int, frame: FrameType | None) -> None:
        calls.append(sig)

    original = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, server_handler)
    try:

        async def scenario() -> None:
            hub = StreamHub(feed=FakeFeed(), status=FakeStatus(), settings=FAST)
            subscriber = await hub.subscribe()
            restore = close_on_exit_signals(hub)

            handler = signal.getsignal(signal.SIGTERM)
            assert callable(handler) and handler is not server_handler
            handler(signal.SIGTERM, None)
            await asyncio.sleep(0)

            assert hub.closed and subscriber.closed
            assert calls == [signal.SIGTERM]
            restore()
            assert signal.getsignal(signal.SIGTERM) is server_handler

        asyncio.run(scenario())
    finally:
        signal.signal(signal.SIGTERM, original)


def test_exit_signal_hook_does_nothing_off_the_main_thread() -> None:
    result: list[object] = []

    def in_thread() -> None:
        async def scenario() -> None:
            hub = StreamHub(feed=FakeFeed(), status=FakeStatus(), settings=FAST)
            before = signal.getsignal(signal.SIGTERM)
            close_on_exit_signals(hub)()
            result.append(signal.getsignal(signal.SIGTERM) is before)

        asyncio.run(scenario())

    thread = threading.Thread(target=in_thread)
    thread.start()
    thread.join()
    assert result == [True]


def test_the_stream_ends_once_the_session_expires(live: LiveServer) -> None:
    with _client() as client, live.stream(client) as response:
        frames = _frames(response)
        next(frames)
        next(frames)

        live.clock.offset = SESSION_TTL + timedelta(minutes=1)
        started = time.monotonic()
        remaining = list(_within(frames))

    # Ended by the first receive after expiry, which a ping timeout bounds.
    assert time.monotonic() - started < HEARTBEAT_S + SLACK_S
    assert all(frame == ": ping" for frame in remaining)
    _wait_for(lambda: live.hub.subscriber_count == 0)


def test_past_the_cap_the_stream_is_503_until_one_closes(live: LiveServer) -> None:
    with contextlib.ExitStack() as stack:
        # Held, because dropping a frame iterator closes its response.
        readers = []
        for _ in range(MAX_STREAMS):
            client = stack.enter_context(_client())
            response = stack.enter_context(live.stream(client))
            readers.append(_frames(response))
            next(readers[-1])
        _wait_for(lambda: live.hub.open_streams == MAX_STREAMS)

        # Streamed, so a regressed cap fails on the status instead of reading an endless body.
        with _client() as client, live.stream(client) as refused:
            assert refused.status_code == HTTPStatus.SERVICE_UNAVAILABLE
            refused.read()
            assert refused.json()["error"]["code"] == "STREAM_BUSY"
            assert "retry-after" in refused.headers

    _wait_for(lambda: live.hub.open_streams == 0)
    with _client() as client, live.stream(client) as response:
        assert response.status_code == HTTPStatus.OK
        assert next(_frames(response)) == "retry: 3000"


def test_a_client_gone_before_the_first_frame_leaves_no_subscriber_or_slot(
    session_factory: sessionmaker[Session],
) -> None:
    settings = _settings()
    hub = StreamHub(feed=FakeFeed(), status=FakeStatus(), settings=FAST)
    app = _app(settings, session_factory, hub)
    app.state.stream_hub = hub
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": STREAM,
        "raw_path": STREAM.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"cookie", f"{SESSION_COOKIE_NAME}={_cookie()}".encode())],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8000),
    }
    sent: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        sent.append(message)
        if message["type"] == "http.response.start":
            raise OSError("client went away")

    async def scenario() -> None:
        with contextlib.suppress(ClientDisconnect, OSError):
            await app(scope, receive, send)
        await asyncio.sleep(FAST.poll_interval_s * 3)

        assert [m["type"] for m in sent] == ["http.response.start"]
        assert sent[0]["status"] == HTTPStatus.OK
        assert hub.subscriber_count == 0
        assert hub.open_streams == 0
        assert hub.loop_task is None
        await hub.aclose()

    asyncio.run(scenario())
