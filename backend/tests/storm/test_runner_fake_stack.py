"""`run_storm` with a fake stack and an httpx mock transport: no subprocess, no socket.

What these pin: the chaos is cancelled and joined before the stack stops (so no worker is
restarted after `stop_all`), a chaos that didn't happen fails the run, the cap scan reaches
the checks, and an explicit drain timeout of 0 is used as given.
"""

import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import httpx
import pytest
from sqlalchemy import Engine

from app.config import Settings
from app.evals.exit_codes import ExitCode
from app.storm import runner
from app.storm.checks import CAP_HIT_MARKER, CheckName, CheckResult, StormReport
from app.storm.processes import StormStackError
from app.storm.runner import ChaosMode, StormOptions, StormOutcome, run_storm
from app.storm.types import StormRepoResults, SubmitTally
from tests.evals.helpers import BuiltDataset
from tests.storm.storm_helpers import GIT, recorded

REPORTS = 10
# Fast: every first send within about 10 ms of real time, one at a time, no resubmits.
FAST = StormOptions(reports=REPORTS, duration_s=1, speed=100, concurrency=1, resubmit_rate=0)
# Long enough that a test finishing well inside it shows the chaos was cancelled, not waited.
LONG_DOWN_S = 30.0
WAIT_S = 0.2


class FakeStack:
    """Records what the runner asks; refuses any start after `stop_all`, as `StormStack` does."""

    def __init__(self, *, logs: list[Path] | None = None, kill_error: bool = False) -> None:
        self.calls: list[str] = []
        self.closed = False
        self.alive: dict[int, bool] = {}
        self.killed = threading.Event()
        self._logs = logs or []
        self._kill_error = kill_error

    def __call__(self, **_kwargs: Any) -> Self:
        return self

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop_all()

    def _refuse_if_closed(self, call: str) -> None:
        self.calls.append(call)
        if self.closed:
            raise StormStackError(f"{call} after stop_all")

    def start_api(self) -> str:
        self._refuse_if_closed("start_api")
        return "http://storm.test"

    def start_worker(self, index: int) -> None:
        self._refuse_if_closed(f"start_worker {index}")
        self.alive[index] = True

    def worker_id(self, index: int) -> str | None:
        return f"fake-worker-{index}" if index in self.alive else None

    def kill_worker(self, index: int) -> int:
        self._refuse_if_closed(f"kill_worker {index}")
        if self._kill_error:
            raise StormStackError(f"Storm worker {index} isn't running")
        self.alive[index] = False
        self.killed.set()
        return -9

    def restart_worker(self, index: int) -> None:
        self._refuse_if_closed(f"restart_worker {index}")
        self.alive[index] = True

    def stop_all(self) -> None:
        self.calls.append("stop_all")
        self.closed = True
        self.alive = dict.fromkeys(self.alive, False)

    def log_paths(self) -> list[Path]:
        return list(self._logs)


def _accept(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(201, json={"report_id": str(uuid.uuid4())})


def _passing(tally: SubmitTally, repo: StormRepoResults, cap_hits: int) -> StormReport:
    """Every check passes, so only the chaos can fail the run."""
    return StormReport(checks=tuple(CheckResult(name, True) for name in CheckName))


@pytest.fixture
def database_url(db_engine: Engine, test_database_url: str) -> str:
    return test_database_url


@pytest.fixture
def storm(tmp_path: Path) -> tuple[BuiltDataset, Settings]:
    return recorded(tmp_path, storm_chaos_wait_s=WAIT_S)


@pytest.fixture
def jobs_held(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[int], None]]:
    """Sets how many jobs worker 1 holds, as the chaos sees it."""
    held = [0]
    monkeypatch.setattr(runner, "_jobs_held", lambda *_args: held[0])

    def set_held(n: int) -> None:
        held[0] = n

    yield set_held


def _run(
    storm: tuple[BuiltDataset, Settings],
    database_url: str,
    options: StormOptions,
    stack: FakeStack,
    transport: httpx.BaseTransport | None = None,
) -> StormOutcome:
    dataset, settings = storm
    return run_storm(
        settings,
        options,
        database_url=database_url,
        dataset_dir=dataset.root,
        git=lambda: GIT,
        say=lambda _line: None,
        parent_env={},
        dotenv_path=None,
        stack_factory=stack,
        transport=transport or httpx.MockTransport(_accept),
    )


def _chaos(**overrides: Any) -> StormOptions:
    fields: dict[str, Any] = {
        "chaos": ChaosMode.KILL_WORKER,
        "chaos_at": 0.3,
        "chaos_down_s": 0.01,
    }
    return replace(FAST, **(fields | overrides))


def test_a_chaos_with_a_job_in_flight_kills_restarts_and_passes(
    storm: tuple[BuiltDataset, Settings],
    database_url: str,
    jobs_held: Callable[[int], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner, "evaluate", _passing)
    jobs_held(1)
    stack = FakeStack()

    outcome = _run(storm, database_url, _chaos(), stack)

    assert outcome.exit_code == ExitCode.OK
    chaos = outcome.results.chaos
    assert chaos is not None
    assert (chaos.happened, chaos.jobs_in_flight, chaos.restarted) == (True, 1, True)
    assert stack.calls.index("kill_worker 1") < stack.calls.index("restart_worker 1")
    assert stack.calls[-1] == "stop_all"


def test_a_kill_with_no_job_in_flight_fails_the_run(
    storm: tuple[BuiltDataset, Settings],
    database_url: str,
    jobs_held: Callable[[int], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner, "evaluate", _passing)
    jobs_held(0)
    stack = FakeStack()

    outcome = _run(storm, database_url, _chaos(), stack)

    assert outcome.exit_code == ExitCode.FAILED
    assert outcome.results.passed is False
    chaos = outcome.results.chaos
    assert chaos is not None
    assert (chaos.happened, chaos.jobs_in_flight) == (False, 0)
    assert chaos.error is not None and "held no job" in chaos.error
    assert "kill_worker 1" not in stack.calls
    summary = "\n".join(runner.render_summary(outcome.results, outcome.path))
    assert "[FAIL] chaos kill-worker" in summary
    assert "held no job" in summary


def test_a_chaos_whose_trigger_is_never_reached_fails_the_run(
    storm: tuple[BuiltDataset, Settings],
    database_url: str,
    jobs_held: Callable[[int], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner, "evaluate", _passing)
    jobs_held(1)
    stack = FakeStack()

    # The CLI caps --chaos-at at 1; past it the trigger is never reached.
    outcome = _run(storm, database_url, _chaos(chaos_at=2.0), stack)

    assert outcome.exit_code == ExitCode.FAILED
    chaos = outcome.results.chaos
    assert chaos is not None
    assert chaos.happened is False and chaos.after_report is None
    assert chaos.error == (
        f"never went off: it waited for {2 * REPORTS} answered first sends, {REPORTS} were answered"
    )
    assert "kill_worker 1" not in stack.calls


def test_a_chaos_whose_kill_raises_fails_the_run(
    storm: tuple[BuiltDataset, Settings],
    database_url: str,
    jobs_held: Callable[[int], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner, "evaluate", _passing)
    jobs_held(1)
    stack = FakeStack(kill_error=True)

    outcome = _run(storm, database_url, _chaos(), stack)

    assert outcome.exit_code == ExitCode.FAILED
    chaos = outcome.results.chaos
    assert chaos is not None
    assert chaos.happened is False
    assert chaos.error == "StormStackError: Storm worker 1 isn't running"
    assert "restart_worker 1" not in stack.calls


def test_a_submitter_that_raises_mid_chaos_leaves_no_child_and_never_restarts(
    storm: tuple[BuiltDataset, Settings],
    database_url: str,
    jobs_held: Callable[[int], None],
) -> None:
    jobs_held(1)
    stack = FakeStack()
    trigger = 3
    posts = [0]

    def breaks_after_the_kill(_request: httpx.Request) -> httpx.Response:
        posts[0] += 1
        if posts[0] <= trigger:
            return _accept(_request)
        # Break only once the worker is down, so the raise lands inside the chaos window.
        assert stack.killed.wait(timeout=5)
        raise RuntimeError("submitter bug")

    started = time.monotonic()
    with pytest.raises(RuntimeError, match="submitter bug"):
        _run(
            storm,
            database_url,
            _chaos(chaos_at=trigger / REPORTS, chaos_down_s=LONG_DOWN_S),
            stack,
            transport=httpx.MockTransport(breaks_after_the_kill),
        )

    assert time.monotonic() - started < LONG_DOWN_S / 2
    assert "kill_worker 1" in stack.calls
    assert "restart_worker 1" not in stack.calls
    assert stack.calls[-1] == "stop_all"
    assert stack.closed and not any(stack.alive.values())
    # The chaos thread has finished, so nothing can restart a worker later.
    assert not [t for t in threading.enumerate() if t.name == "storm-chaos"]


def test_a_cap_warning_in_a_worker_log_fails_cap_never_fired(
    storm: tuple[BuiltDataset, Settings], database_url: str, tmp_path: Path
) -> None:
    log = tmp_path / "worker-1.log"
    log.write_text(f"WARNING merge candidate search {CAP_HIT_MARKER} (50)\n")

    outcome = _run(storm, database_url, FAST, FakeStack(logs=[log]))

    assert outcome.exit_code == ExitCode.FAILED
    [cap] = [c for c in outcome.report.checks if c.name is CheckName.CAP_NEVER_FIRED]
    assert cap.passed is False
    assert cap.details == (f"1 '{CAP_HIT_MARKER}' warnings in the worker logs",)


def test_an_explicit_drain_timeout_of_zero_is_used_as_given(
    storm: tuple[BuiltDataset, Settings], database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[float] = []

    def spy(_factory: object, _prefix: str, timeout_s: float, _poll_s: float) -> bool:
        seen.append(timeout_s)
        return True

    monkeypatch.setattr(runner, "_wait_for_drain", spy)

    _run(storm, database_url, replace(FAST, drain_timeout_s=0.0), FakeStack())

    assert seen == [0.0]
