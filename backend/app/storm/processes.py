"""The storm's own api and worker subprocesses (Feature 9, task 23).

The storm never touches the dev stack. It starts the api (uvicorn) on a free 127.0.0.1 port
and N workers (`python -m app.worker.main`) on the storm database, in replay mode, with a
fresh simulator token and no model key. Use `StormStack` as a context manager, or call
`stop_all()` in a `finally`, so no child outlives the run.

The children run with the run directory as their working directory, so the settings never
read `backend/.env` themselves: `build_storm_env` copies it in, minus the model and tracing
keys. A key left out of the environment would otherwise come back from that file.
"""

import contextlib
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from types import TracebackType
from typing import IO, Self

import httpx
from dotenv import dotenv_values

from app.config import Settings
from app.db.maintenance import BACKEND_DIR, check_eval_database_url
from app.domain.enums import ExtractionMode
from app.main import API_PREFIX

HEALTH_PATH = f"{API_PREFIX}/health"
LOOPBACK = "127.0.0.1"
# Never passed to a child, whatever the case: the storm replays and must not call a model.
# GOOGLE_API_KEY is the Google client library's own fallback for the same key. The LangSmith
# keys go too, so a child can't send traces (tracing is cut, D12; it is also turned off below).
SCRUBBED_KEYS = frozenset(
    {"GEMINI_API_KEY", "GOOGLE_API_KEY", "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"}
)
# Unset in the children: the passcode gate and Supabase storage don't apply to a storm.
UNSET_KEYS = frozenset({"INTAKE_PASSCODE", "SUPABASE_URL", "SUPABASE_SERVICE_KEY"})
DEFAULT_DOTENV = BACKEND_DIR / ".env"
# What `Worker.run` logs once it starts polling (app/worker/main.py).
WORKER_READY_MARKER = b" polling topic "
# How often the start methods poll /health or a worker log; the start timeout bounds it.
_START_POLL_S = 0.2
_HEALTH_REQUEST_TIMEOUT_S = 1.0
# Random bytes per token: `secrets.token_urlsafe(32)` gives 43 characters.
_TOKEN_BYTES = 32


class StormStackError(RuntimeError):
    """A storm child couldn't be built, started or stopped as asked."""


def checked_storm_database_url(settings: Settings) -> str:
    """STORM_DATABASE_URL, once it is safe to drop: it must end in `_eval` and differ from
    the app's, the tests' and the recorder's databases (the recorder's holds the call
    budget). Raises `UnsafeEvalDatabaseError` otherwise."""
    url = settings.storm_database_url
    check_eval_database_url(
        url,
        database_url=settings.database_url,
        test_database_url=settings.test_database_url,
        record_database_url=settings.record_database_url,
    )
    return url


def new_simulator_token() -> str:
    """A fresh SIMULATOR_TOKEN for one run (well over the 32-character floor)."""
    return secrets.token_urlsafe(_TOKEN_BYTES)


def build_storm_env(
    settings: Settings,
    *,
    database_url: str,
    run_dir: Path,
    simulator_token: str,
    parent_env: Mapping[str, str],
    dotenv_path: Path | None = DEFAULT_DOTENV,
) -> dict[str, str]:
    """The environment for every storm child.

    The parent's `.env` and environment (in that order, so the environment wins, as in
    Settings), minus the model and tracing keys, the passcode and Supabase, plus the storm's
    settings (tracing off).
    """
    cache_dir = settings.replay_cache_dir.resolve()
    if not cache_dir.is_dir():
        raise StormStackError(
            f"REPLAY_CACHE_DIR {cache_dir} is not a directory; the storm replays from it."
        )
    # None reads no file: the tests pin the children to their own settings this way.
    raw = {} if dotenv_path is None else dotenv_values(dotenv_path)
    file_values = {k: v for k, v in raw.items() if v is not None}
    env = {
        key: value
        for key, value in {**file_values, **parent_env}.items()
        if key.upper() not in SCRUBBED_KEYS | UNSET_KEYS
    }
    # Drop any other spelling of the keys set below, so the value here is the one used.
    overrides = {
        "DATABASE_URL": database_url,
        "EXTRACTION_MODE": ExtractionMode.REPLAY.value,
        "SIMULATOR_TOKEN": simulator_token,
        "REPLAY_CACHE_DIR": str(cache_dir),
        "MEDIA_STORE": "local",
        "MEDIA_LOCAL_DIR": str((run_dir / "media").resolve()),
        "QUEUE_LEASE_S": str(settings.storm_queue_lease_s),
        "PYTHONPATH": _python_path(env.get("PYTHONPATH")),
        "PYTHONUNBUFFERED": "1",
        "LANGSMITH_TRACING": "false",
        "LANGCHAIN_TRACING_V2": "false",
    }
    env = {k: v for k, v in env.items() if k.upper() not in overrides}
    return env | overrides


def _python_path(existing: str | None) -> str:
    # The children run from the run directory, so `app` must be importable from backend/.
    return str(BACKEND_DIR) if not existing else f"{BACKEND_DIR}:{existing}"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((LOOPBACK, 0))
        port: int = sock.getsockname()[1]
        return port


class _Child:
    def __init__(
        self,
        process: subprocess.Popen[bytes],
        log: IO[bytes],
        log_path: Path,
        worker_id: str | None,
    ) -> None:
        self.process = process
        self.log = log
        self.log_path = log_path
        self.worker_id = worker_id


class StormStack:
    def __init__(
        self,
        *,
        run_dir: Path,
        env: Mapping[str, str],
        start_timeout_s: float,
        stop_timeout_s: float,
        python: str = sys.executable,
    ) -> None:
        self.run_dir = run_dir
        self._env = dict(env)
        self._start_timeout_s = start_timeout_s
        self._stop_timeout_s = stop_timeout_s
        self._python = python
        self._api: _Child | None = None
        self._workers: dict[int, _Child] = {}
        # Every child ever started, including killed workers, so stop_all misses none.
        self._started: list[_Child] = []
        # Set by stop_all. The chaos runs on its own thread, so a spawn and stop_all share
        # the lock: a child is either in `_started` before stop_all looks, or never started.
        self._closed = False
        self._lock = threading.Lock()
        self.base_url: str | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop_all()

    def _refuse_if_closed(self) -> None:
        if self._closed:
            raise StormStackError("The storm stack is stopped; it starts no more children")

    def _spawn(self, args: list[str], log_name: str, extra_env: Mapping[str, str]) -> _Child:
        with self._lock:
            self._refuse_if_closed()
            self.run_dir.mkdir(parents=True, exist_ok=True)
            (self.run_dir / "media").mkdir(exist_ok=True)
            log_path = self.run_dir / log_name
            # Appended, so a restarted worker's log keeps the killed run's lines for the cap
            # scan.
            log = log_path.open("ab")
            try:
                process = subprocess.Popen(
                    [self._python, *args],
                    cwd=self.run_dir,
                    env=self._env | dict(extra_env),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                )
            except OSError:
                log.close()
                raise
            child = _Child(process, log, log_path, extra_env.get("WORKER_ID"))
            self._started.append(child)
            return child

    def start_api(self) -> str:
        """Start the api on a free loopback port and wait until /health answers 200.

        Returns the base URL. Raises StormStackError, naming the log, if the api exits or
        doesn't answer within the start timeout.
        """
        self._refuse_if_closed()
        if self._api is not None and self._api.process.poll() is None:
            raise StormStackError("The storm api is already running")
        port = _free_port()
        args = ["-m", "uvicorn", "app.main:create_app", "--factory"]
        child = self._spawn([*args, "--host", LOOPBACK, "--port", str(port)], "api.log", {})
        self._api = child
        base_url = f"http://{LOOPBACK}:{port}"
        self._wait_for_health(child, base_url)
        self.base_url = base_url
        return base_url

    def _wait_for_health(self, child: _Child, base_url: str) -> None:
        deadline = time.monotonic() + self._start_timeout_s
        last = "no answer"
        while time.monotonic() < deadline:
            code = child.process.poll()
            if code is not None:
                raise StormStackError(
                    f"The storm api exited with {code} before answering; see {child.log_path}"
                )
            try:
                response = httpx.get(f"{base_url}{HEALTH_PATH}", timeout=_HEALTH_REQUEST_TIMEOUT_S)
                if response.status_code == httpx.codes.OK:
                    return
                last = f"HTTP {response.status_code}"
            except httpx.TransportError as err:
                last = type(err).__name__
            time.sleep(_START_POLL_S)
        raise StormStackError(
            f"The storm api didn't answer {HEALTH_PATH} within {self._start_timeout_s} s "
            f"(last: {last}); see {child.log_path}"
        )

    def start_worker(self, index: int) -> None:
        """Start worker `index` and wait until it logs that it is polling.

        Raises StormStackError, naming the log, if it exits or isn't polling within the
        start timeout (a bad replay cache, for example, stops it at once).
        """
        self._refuse_if_closed()
        if self.worker_alive(index):
            raise StormStackError(f"Storm worker {index} is already running")
        log_name = f"worker-{index}.log"
        generation = sum(1 for c in self._started if c.log_path.name == log_name)
        log_path = self.run_dir / log_name
        # The log is appended to across restarts; only this start's lines count.
        offset = log_path.stat().st_size if log_path.exists() else 0
        child = self._spawn(
            ["-m", "app.worker.main"],
            log_name,
            {"WORKER_ID": f"storm-worker-{index}-{generation}"},
        )
        self._workers[index] = child
        self._wait_for_worker(child, offset)

    def _wait_for_worker(self, child: _Child, offset: int) -> None:
        deadline = time.monotonic() + self._start_timeout_s
        while time.monotonic() < deadline:
            with child.log_path.open("rb") as log:
                log.seek(offset)
                if WORKER_READY_MARKER in log.read():
                    return
            code = child.process.poll()
            if code is not None:
                raise StormStackError(
                    f"A storm worker exited with {code} at startup; see {child.log_path}"
                )
            time.sleep(_START_POLL_S)
        raise StormStackError(
            f"A storm worker wasn't polling within {self._start_timeout_s} s; see {child.log_path}"
        )

    def worker_id(self, index: int) -> str | None:
        """The WORKER_ID of worker `index`'s latest start (its jobs' `locked_by`)."""
        child = self._workers.get(index)
        return None if child is None else child.worker_id

    def worker_alive(self, index: int) -> bool:
        child = self._workers.get(index)
        return child is not None and child.process.poll() is None

    def kill_worker(self, index: int) -> int:
        """SIGKILL worker `index` (no cleanup, as in a crash) and return its exit status."""
        child = self._workers.get(index)
        if child is None or child.process.poll() is not None:
            raise StormStackError(f"Storm worker {index} isn't running")
        child.process.send_signal(signal.SIGKILL)
        code = child.process.wait()
        child.log.close()
        return code

    def restart_worker(self, index: int) -> None:
        self._refuse_if_closed()
        if self.worker_alive(index):
            raise StormStackError(f"Storm worker {index} is still running; kill it first")
        self.start_worker(index)

    def children(self) -> list[subprocess.Popen[bytes]]:
        return [child.process for child in self._started]

    def log_paths(self) -> list[Path]:
        """The worker logs (one per index), which the cap check scans."""
        return sorted({c.log_path for c in self._started if c.log_path.name.startswith("worker-")})

    def stop_all(self) -> None:
        """SIGTERM every live child, SIGKILL any still alive after the stop timeout.

        Never raises for one child, so the rest are still stopped; safe to call twice. After
        it, every start raises StormStackError.
        """
        with self._lock:
            self._closed = True
            started = list(self._started)
        live = [c for c in started if c.process.poll() is None]
        for child in live:
            _signal(child.process, signal.SIGTERM)
        deadline = time.monotonic() + self._stop_timeout_s
        for child in live:
            try:
                child.process.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                _signal(child.process, signal.SIGKILL)
                child.process.wait()
        for child in started:
            child.log.close()


def _signal(process: subprocess.Popen[bytes], sig: signal.Signals) -> None:
    with contextlib.suppress(ProcessLookupError):
        process.send_signal(sig)
