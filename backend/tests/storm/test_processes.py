"""The storm's process control: the child environment, and real api and worker subprocesses.

The environment tests are plain unit tests. The subprocess tests are marked `storm` (plain
`pytest` skips them; `make test-evals` runs them) and use a scratch database.
"""

import os
import signal
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from app.config import SIMULATOR_TOKEN_MIN_LENGTH, Settings
from app.db.maintenance import BACKEND_DIR, UnsafeEvalDatabaseError, migrate_head
from app.storm.processes import (
    HEALTH_PATH,
    StormStack,
    StormStackError,
    build_storm_env,
    checked_storm_database_url,
    new_simulator_token,
)

SECRET = "AIza-not-a-real-key"


def _env(
    tmp_path: Path,
    *,
    parent: dict[str, str] | None = None,
    dotenv: str = "",
    database_url: str = "postgresql+psycopg://triage:triage@localhost:5435/triage_storm_eval",
) -> dict[str, str]:
    dotenv_path = tmp_path / "parent.env"
    dotenv_path.write_text(dotenv)
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir(exist_ok=True)
    return build_storm_env(
        Settings(replay_cache_dir=cache_dir, _env_file=None),
        database_url=database_url,
        run_dir=tmp_path / "run",
        simulator_token=new_simulator_token(),
        parent_env=parent if parent is not None else {"PATH": "/usr/bin"},
        dotenv_path=dotenv_path,
    )


def test_the_env_never_carries_a_model_key(tmp_path: Path) -> None:
    env = _env(
        tmp_path,
        parent={"PATH": "/usr/bin", "GEMINI_API_KEY": SECRET, "google_api_key": SECRET},
        dotenv=f"GEMINI_API_KEY={SECRET}\ngemini_api_key={SECRET}\nTOWN_TZ=America/Chicago\n",
    )

    assert not {k for k in env if k.upper() in {"GEMINI_API_KEY", "GOOGLE_API_KEY"}}
    assert SECRET not in env.values()
    # The rest of the parent's .env still reaches the children, so they see the same town.
    assert env["TOWN_TZ"] == "America/Chicago"
    assert env["PATH"] == "/usr/bin"


def test_the_env_never_carries_a_tracing_key_and_turns_tracing_off(tmp_path: Path) -> None:
    env = _env(
        tmp_path,
        parent={
            "PATH": "/usr/bin",
            "LANGSMITH_API_KEY": SECRET,
            "langchain_api_key": SECRET,
            "LANGSMITH_TRACING": "true",
            "langchain_tracing_v2": "true",
        },
        dotenv=f"langsmith_api_key={SECRET}\nLANGCHAIN_API_KEY={SECRET}\n",
    )

    assert not {k for k in env if k.upper() in {"LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"}}
    assert SECRET not in env.values()
    tracing = {k: v for k, v in env.items() if "TRACING" in k.upper()}
    assert tracing == {"LANGSMITH_TRACING": "false", "LANGCHAIN_TRACING_V2": "false"}


def test_the_env_runs_replay_on_the_storm_database(tmp_path: Path) -> None:
    url = "postgresql+psycopg://triage:triage@localhost:5435/x_storm_eval"
    env = _env(
        tmp_path,
        parent={"EXTRACTION_MODE": "live", "DATABASE_URL": "postgresql://dev", "MEDIA_STORE": "x"},
        dotenv="INTAKE_PASSCODE=letmein\nQUEUE_LEASE_S=60\n",
        database_url=url,
    )

    assert env["EXTRACTION_MODE"] == "replay"
    assert env["DATABASE_URL"] == url
    assert env["QUEUE_LEASE_S"] == str(Settings(_env_file=None).storm_queue_lease_s)
    assert env["MEDIA_STORE"] == "local"
    assert env["MEDIA_LOCAL_DIR"] == str((tmp_path / "run" / "media").resolve())
    assert env["REPLAY_CACHE_DIR"] == str((tmp_path / "cache").resolve())
    assert "INTAKE_PASSCODE" not in env
    assert len(env["SIMULATOR_TOKEN"]) >= SIMULATOR_TOKEN_MIN_LENGTH
    assert env["PYTHONPATH"].split(":")[0] == str(BACKEND_DIR)


def test_each_run_gets_its_own_token() -> None:
    assert new_simulator_token() != new_simulator_token()
    assert len(new_simulator_token()) >= SIMULATOR_TOKEN_MIN_LENGTH


def test_the_env_refuses_a_relative_or_missing_cache(tmp_path: Path) -> None:
    with pytest.raises(StormStackError, match="REPLAY_CACHE_DIR"):
        build_storm_env(
            Settings(replay_cache_dir=tmp_path / "absent", _env_file=None),
            database_url="postgresql+psycopg://x@localhost/y_eval",
            run_dir=tmp_path / "run",
            simulator_token=new_simulator_token(),
            parent_env={},
            dotenv_path=tmp_path / "none.env",
        )


SERVER = "postgresql+psycopg://triage:triage@localhost:5435"


def test_the_storm_database_guard_accepts_the_default() -> None:
    settings = Settings(_env_file=None)

    assert checked_storm_database_url(settings) == settings.storm_database_url


@pytest.mark.parametrize(
    ("field", "name"),
    [
        ("record_database_url", "RECORD_DATABASE_URL"),
        ("database_url", "DATABASE_URL"),
        ("test_database_url", "TEST_DATABASE_URL"),
    ],
)
def test_the_storm_database_guard_refuses_a_shared_database(field: str, name: str) -> None:
    # Each would have to end in _eval to get this far; the recorder's really does.
    shared = f"{SERVER}/shared_eval"
    settings = Settings(_env_file=None, storm_database_url=shared).model_copy(
        update={field: shared}
    )

    with pytest.raises(UnsafeEvalDatabaseError, match=name):
        checked_storm_database_url(settings)


def test_the_storm_database_guard_refuses_a_name_without_eval() -> None:
    settings = Settings(_env_file=None, storm_database_url=f"{SERVER}/triage")

    with pytest.raises(UnsafeEvalDatabaseError, match="_eval"):
        checked_storm_database_url(settings)


def test_a_stopped_stack_refuses_to_start_any_child(tmp_path: Path) -> None:
    # A python that doesn't exist: if the guard ever let a start through, it fails loudly.
    stack = StormStack(
        run_dir=tmp_path / "run",
        env={},
        start_timeout_s=1,
        stop_timeout_s=1,
        python=str(tmp_path / "no-such-python"),
    )
    stack.stop_all()

    with pytest.raises(StormStackError, match="stopped"):
        stack.start_api()
    with pytest.raises(StormStackError, match="stopped"):
        stack.start_worker(1)
    with pytest.raises(StormStackError, match="stopped"):
        stack.restart_worker(1)
    assert stack.children() == []
    assert not (tmp_path / "run").exists()


# Real subprocesses on a scratch database.


@pytest.fixture
def storm_env(tmp_path: Path, scratch_database_url: str) -> dict[str, str]:
    migrate_head(scratch_database_url)
    # The real PATH and HOME, so the venv's python and its packages resolve.
    parent = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "VIRTUAL_ENV"}}
    return _env(tmp_path, database_url=scratch_database_url, parent=parent)


@pytest.fixture
def stack(tmp_path: Path, storm_env: dict[str, str]) -> Iterator[StormStack]:
    settings = Settings(_env_file=None)
    stack = StormStack(
        run_dir=tmp_path / "run",
        env=storm_env,
        start_timeout_s=settings.storm_start_timeout_s,
        stop_timeout_s=settings.storm_stop_timeout_s,
    )
    try:
        yield stack
    finally:
        stack.stop_all()


@pytest.mark.storm
def test_the_api_answers_health_on_a_loopback_port(stack: StormStack) -> None:
    base_url = stack.start_api()

    assert base_url.startswith("http://127.0.0.1:")
    assert httpx.get(f"{base_url}{HEALTH_PATH}", timeout=5).status_code == 200
    assert (stack.run_dir / "api.log").exists()


@pytest.mark.storm
def test_a_killed_worker_exits_with_sigkill_and_restarts(stack: StormStack) -> None:
    stack.start_worker(1)
    assert stack.worker_alive(1)

    assert stack.kill_worker(1) == -signal.SIGKILL
    assert not stack.worker_alive(1)

    stack.restart_worker(1)
    assert stack.worker_alive(1)
    assert stack.log_paths() == [stack.run_dir / "worker-1.log"]


@pytest.mark.storm
def test_stop_all_leaves_no_child_alive(stack: StormStack) -> None:
    stack.start_api()
    stack.start_worker(1)
    stack.start_worker(2)
    children = stack.children()
    assert len(children) == 3

    stack.stop_all()

    assert all(child.poll() is not None for child in children)
    stack.stop_all()  # a second call is harmless


@pytest.mark.storm
def test_an_api_that_dies_at_startup_fails_fast(tmp_path: Path, storm_env: dict[str, str]) -> None:
    stack = StormStack(
        run_dir=tmp_path / "run",
        env=storm_env | {"QUEUE_LEASE_S": "-1"},
        start_timeout_s=60,
        stop_timeout_s=5,
    )
    try:
        with pytest.raises(StormStackError, match=r"api\.log"):
            stack.start_api()
    finally:
        stack.stop_all()
    assert all(child.poll() is not None for child in stack.children())


@pytest.mark.storm
def test_start_worker_returns_once_the_worker_polls(stack: StormStack) -> None:
    stack.start_worker(1)

    log = (stack.run_dir / "worker-1.log").read_text()
    assert "polling topic" in log
    assert stack.worker_id(1) == "storm-worker-1-0"
    assert "Worker storm-worker-1-0 polling" in log
    assert stack.worker_id(2) is None


@pytest.mark.storm
def test_a_worker_that_cannot_start_fails_fast(tmp_path: Path, storm_env: dict[str, str]) -> None:
    missing_cache = str(tmp_path / "no-such-cache")
    with (
        StormStack(
            run_dir=tmp_path / "run",
            env=storm_env | {"REPLAY_CACHE_DIR": missing_cache},
            start_timeout_s=60,
            stop_timeout_s=5,
        ) as stack,
        pytest.raises(StormStackError, match=r"worker-1\.log"),
    ):
        stack.start_worker(1)
    assert all(child.poll() is not None for child in stack.children())
