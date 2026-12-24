"""SIGTERM with a stream open: the real uvicorn process exits promptly (week-3 review).

Run without `--timeout-graceful-shutdown`, so nothing caps a shutdown that waits on the
stream. This checks the whole process, not the hook alone: uvicorn 0.58 also ends the
stream with the hook removed (checked by hand), and `test_stream_api.py` tests the hook.
"""

import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import httpx
import pytest
from sqlalchemy import Engine

from app.api.deps import SESSION_COOKIE_NAME
from app.security.session_token import SessionTokens

SECRET = "s" * 32
STARTUP_TIMEOUT_S = 15.0
EXIT_BOUND_S = 6.0
READ_TIMEOUT_S = 5.0


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


@pytest.fixture
def server(
    db_engine: Engine, test_database_url: str
) -> Iterator[tuple[subprocess.Popen[bytes], str]]:
    port = _free_port()
    env = {
        **os.environ,
        "DATABASE_URL": test_database_url,
        "DISPATCHER_PASSWORD": "pw",
        "SESSION_SECRET": SECRET,
        "STREAM_HEARTBEAT_S": "0.2",
        "STREAM_POLL_INTERVAL_S": "0.1",
    }
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        env=env,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while True:
        assert process.poll() is None, "uvicorn exited during startup"
        assert time.monotonic() < deadline, "uvicorn didn't start"
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                break
        except OSError:
            time.sleep(0.05)
    try:
        yield process, base_url
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


def test_sigterm_with_an_open_stream_exits_promptly(
    server: tuple[subprocess.Popen[bytes], str],
) -> None:
    process, base_url = server
    cookie = SessionTokens(secret=SECRET, ttl=timedelta(hours=12)).sign("Sam", datetime.now(UTC))
    with httpx.Client(timeout=httpx.Timeout(READ_TIMEOUT_S)) as client:
        client.cookies.set(SESSION_COOKIE_NAME, cookie)
        with client.stream("GET", f"{base_url}/api/v1/stream") as response:
            assert response.status_code == HTTPStatus.OK
            assert next(response.iter_text()).startswith("retry:")

            started = time.monotonic()
            process.send_signal(signal.SIGTERM)
            try:
                process.wait(EXIT_BOUND_S)
            except subprocess.TimeoutExpired:
                pytest.fail(f"uvicorn still running {EXIT_BOUND_S} s after SIGTERM")

    assert time.monotonic() - started < EXIT_BOUND_S
    # Uvicorn re-raises the signal once its shutdown has finished, so -SIGTERM is clean.
    assert process.returncode in (0, -signal.SIGTERM)
