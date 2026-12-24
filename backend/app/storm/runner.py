"""The storm replay (composition root, Feature 9 task 25).

`run_command` guards STORM_DATABASE_URL, drops, re-creates and migrates it, then
`run_storm`:

1. `prepare_storm`: load the dataset and the recorded cache. The content pool is every item
   with a damage type whose content has a recorded answer (the storm pool is cut, Q4), and
   `generate` makes the seeded plan. Nothing has started yet, so a bad dataset costs nothing.
2. Start the api and the workers as subprocesses (`StormStack`, replay mode, no model key).
3. Submit the plan over HTTP. With `--chaos kill-worker`, once `chaos_at` of the first sends
   are answered, worker 1 is SIGKILLed, left down for `chaos_down_s`, then restarted, on its
   own thread (the progress callback runs on a sender thread and must return at once).
   A sampler thread records the queue depth every `STORM_SAMPLE_INTERVAL_S`.
4. Wait for the run's queue to empty, for at most the drain timeout. Jobs still waiting are
   reported as lost, never waited on forever. Then stop every child.
5. The five checks (`app.storm.checks`), the extra stats (reports per minute, submit-to-
   placed latency, the max queue depth, and the merge precision and recall against the
   generator's truth, labelled "storm (synthetic)"), and the results file
   `EVALS_DIR/results/<date>-<sha7>-storm-replay.json`. Exit 1 if any check fails.

**Incident count (lead decision):** the generator keeps its per-incident report mix (1: 45%,
2: 22%, 3: 13%, 4-10: the rest), so the incident count follows from it: about 185 for 500
reports, not the plan's `reports x 120 / 500`. The results file records the count.

Replay only: the children never get a model key, so no model can be called.
"""

import logging
import math
import os
import secrets
import statistics
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from types import TracebackType
from typing import Final, Protocol, Self, TextIO

import httpx
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.maintenance import (
    BACKEND_DIR,
    EVAL_DATABASE_SUFFIX,
    UnsafeEvalDatabaseError,
    create_database,
    drop_database,
    migrate_head,
)
from app.db.session import make_engine, make_session_factory
from app.domain.enums import SourceType
from app.evals.dataset import (
    PHOTOS_DIR,
    REPORTS_FILE,
    DatasetError,
    DatasetReport,
    load_reports,
    read_dataset_version,
)
from app.evals.exit_codes import ExitCode
from app.evals.harness import RECEIVED_BASE
from app.evals.metrics import Ratio, pairwise
from app.evals.results import GitState, GitStateError, git_state, results_path
from app.evals.validate import report_content_hash
from app.extraction.replay_cache import ReplayCache, ReplayCacheError
from app.repositories.eval_repository import EvalRepository
from app.repositories.storm_repository import StormRepository
from app.storm.checks import StormReport, count_cap_hits, evaluate
from app.storm.generate import ContentItem, StormParams, StormPlan, StormPlanError, generate
from app.storm.processes import (
    DEFAULT_DOTENV,
    StormStack,
    StormStackError,
    build_storm_env,
    checked_storm_database_url,
    new_simulator_token,
)
from app.storm.submit import Submitter, run_prefix
from app.storm.types import StormRepoResults, SubmitTally

logger = logging.getLogger(__name__)

REPO_DIR: Final = BACKEND_DIR.parent
RESULTS_DIR_NAME: Final = "results"
RUNS_DIR_NAME: Final = "runs"
RESULTS_SPLIT: Final = "storm"
SYNTHETIC_LABEL: Final = "storm (synthetic)"
# The planned storm (`make storm` and the CLI defaults).
DEFAULT_REPORTS: Final = 500
DEFAULT_DURATION_S: Final = 600.0
DEFAULT_SEED: Final = 42
DEFAULT_CONCURRENCY: Final = 3
DEFAULT_WORKERS: Final = 1
DEFAULT_TIME_SCALE: Final = 36.0
DEFAULT_RESUBMIT_RATE: Final = 0.05
DEFAULT_CHAOS_AT: Final = 0.4
DEFAULT_CHAOS_DOWN_S: Final = 10.0
# The worker the chaos kills.
CHAOS_WORKER: Final = 1
P95: Final = 0.95
# How often the chaos checks whether worker 1 holds a job; short, so the kill lands mid-job.
_CHAOS_POLL_S: Final = 0.005

Say = Callable[[str], None]


class StormAborted(RuntimeError):
    """The storm stopped before starting anything. The message says what to fix."""


class ChaosMode(StrEnum):
    KILL_WORKER = "kill-worker"


@dataclass(frozen=True, slots=True)
class StormOptions:
    reports: int = DEFAULT_REPORTS
    duration_s: float = DEFAULT_DURATION_S
    seed: int = DEFAULT_SEED
    speed: float = 1.0
    concurrency: int = DEFAULT_CONCURRENCY
    # The CLI asks for at least 1; 0 (no worker) is how a test makes the queue stick.
    workers: int = DEFAULT_WORKERS
    time_scale: float = DEFAULT_TIME_SCALE
    resubmit_rate: float = DEFAULT_RESUBMIT_RATE
    chaos: ChaosMode | None = None
    chaos_at: float = DEFAULT_CHAOS_AT
    chaos_down_s: float = DEFAULT_CHAOS_DOWN_S
    # None: `drain_timeout_s(settings)`.
    drain_timeout_s: float | None = None


def drain_timeout_s(settings: Settings) -> float:
    return (
        settings.storm_drain_lease_multiple * settings.storm_queue_lease_s
        + settings.storm_drain_extra_s
    )


@dataclass(frozen=True)
class StormInputs:
    """What the storm sends, prepared before anything starts."""

    plan: StormPlan
    pool: tuple[ContentItem, ...]
    content: Mapping[str, DatasetReport]
    content_hashes: Mapping[str, str]  # eval_id -> content hash
    photos_dir: Path
    dataset_version: str


def prepare_storm(settings: Settings, options: StormOptions, *, dataset_dir: Path) -> StormInputs:
    try:
        items = load_reports(dataset_dir / REPORTS_FILE)
        cache = ReplayCache.load(
            settings.replay_cache_dir,
            prompt_version=settings.prompt_version,
            model=settings.replay_model,
            embedding_model=settings.embedding_model,
        )
    except (DatasetError, ReplayCacheError) as err:
        raise StormAborted(str(err)) from err
    hashes = {item.eval_id: report_content_hash(dataset_dir, item) for item in items}
    covered = [
        item
        for item in items
        if item.label.damage_type is not None and cache.lookup(hashes[item.eval_id]) is not None
    ]
    if not covered:
        raise StormAborted(
            "No dataset item with a damage type has a recorded answer in the replay cache; "
            "run `python -m app.evals record` first."
        )
    pool = tuple(ContentItem(item.eval_id, item.label.damage_type) for item in covered)
    params = StormParams(
        reports=options.reports,
        duration_s=options.duration_s,
        start=RECEIVED_BASE,
        time_scale=options.time_scale,
        resubmit_rate=options.resubmit_rate,
    )
    try:
        plan = generate(params, pool, settings.town_bbox, options.seed)
    except StormPlanError as err:
        raise StormAborted(str(err)) from err
    return StormInputs(
        plan=plan,
        pool=pool,
        content={item.eval_id: item for item in covered},
        content_hashes={item.eval_id: hashes[item.eval_id] for item in covered},
        photos_dir=dataset_dir / PHOTOS_DIR,
        dataset_version=read_dataset_version(dataset_dir) or "",
    )


# --- the results file ---

_MODEL = ConfigDict(extra="forbid", frozen=True)


class RatioOut(BaseModel):
    model_config = _MODEL
    num: int
    den: int
    value: float | None

    @classmethod
    def of(cls, ratio: Ratio) -> "RatioOut":
        return cls(num=ratio.num, den=ratio.den, value=ratio.value)


class CheckOut(BaseModel):
    model_config = _MODEL
    name: str
    passed: bool
    details: list[str]


class ChaosOut(BaseModel):
    model_config = _MODEL
    mode: str
    at: float
    down_s: float
    # The first send whose answer set it off; None if it never went off.
    after_report: int | None
    jobs_in_flight: int | None
    worker_exit_code: int | None
    restarted: bool
    error: str | None
    # Killed with a job in flight and restarted; a run whose chaos didn't happen fails.
    happened: bool


class LatencyOut(BaseModel):
    model_config = _MODEL
    samples: int
    median_s: float | None
    p95_s: float | None


class QueueDepthOut(BaseModel):
    model_config = _MODEL
    samples: int
    max: int | None


class SyntheticMergeOut(BaseModel):
    model_config = _MODEL
    label: str
    precision: RatioOut
    recall: RatioOut


class StormStats(BaseModel):
    model_config = _MODEL
    accepted: int
    stored: int
    resubmits_sent: int
    connection_retries: int
    status_counts: dict[str, int]
    submit_s: float
    reports_per_minute: float | None
    latency: LatencyOut
    queue_depth: QueueDepthOut
    drain_timed_out: bool
    synthetic_merge: SyntheticMergeOut


class StormRunInfo(BaseModel):
    model_config = _MODEL
    run_id: str
    git_sha: str
    dirty: bool
    dataset_version: str
    replay_model: str
    prompt_version: str
    embedding_model: str
    seed: int
    reports: int
    incidents: int
    pool_items: int
    duration_s: float
    speed: float
    concurrency: int
    workers: int
    time_scale: float
    resubmit_rate: float
    queue_lease_s: int
    received_start: datetime
    run_at: datetime
    elapsed_s: float


class StormResults(BaseModel):
    model_config = _MODEL
    run: StormRunInfo
    passed: bool
    exit_code: int
    checks: list[CheckOut]
    cache_miss_hashes: list[str]
    chaos: ChaosOut | None
    stats: StormStats


@dataclass(frozen=True)
class StormOutcome:
    results: StormResults
    path: Path
    plan: StormPlan
    report: StormReport
    repo_results: StormRepoResults

    @property
    def exit_code(self) -> ExitCode:
        return ExitCode(self.results.exit_code)


# --- the running parts ---


class ChaosStack(Protocol):
    """What the chaos needs from the stack (`StormStack`, or a fake in the tests)."""

    def worker_id(self, index: int) -> str | None: ...

    def kill_worker(self, index: int) -> int: ...

    def restart_worker(self, index: int) -> None: ...


class StackLike(ChaosStack, Protocol):
    """What `run_storm` needs from the stack. `StormStack` is the real one."""

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...

    def start_api(self) -> str: ...

    def start_worker(self, index: int) -> None: ...

    def log_paths(self) -> list[Path]: ...


StackFactory = Callable[..., StackLike]


def _jobs_held(session_factory: sessionmaker[Session], prefix: str, worker_id: str) -> int:
    with session_factory() as session:
        return StormRepository(session).jobs_held(prefix, worker_id)


@dataclass
class _Chaos:
    """Kills, waits and restarts worker 1 on its own thread, once.

    Once triggered it waits (up to `wait_s`) until worker 1 holds a claimed, unsettled job,
    then kills it, so the kill lands mid-job rather than between polls (edge case 7). If no
    job is held by then it never kills, and the chaos counts as not having happened.
    `cancel` stops it at its next wait, before a kill or a restart; the runner cancels and
    joins it before the stack stops, so no worker is ever restarted after `stop_all`.
    """

    stack: ChaosStack
    # worker ID -> the run's jobs it holds (claimed, unsettled).
    jobs_held: Callable[[str], int]
    trigger_at: int
    down_s: float
    wait_s: float
    after_report: int | None = None
    # The most first sends seen answered, for the message when the trigger is never reached.
    answered: int = 0
    # The jobs worker 1 held just before the kill (0 if the wait ran out: no kill then).
    jobs_in_flight: int | None = None
    worker_exit_code: int | None = None
    restarted: bool = False
    error: str | None = None
    _thread: threading.Thread | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _cancel: threading.Event = field(default_factory=threading.Event)

    def on_progress(self, answered: int) -> None:
        with self._lock:
            self.answered = max(self.answered, answered)
            if self._thread is not None or self._cancel.is_set() or answered < self.trigger_at:
                return
            self.after_report = answered
            self._thread = threading.Thread(target=self._run, name="storm-chaos", daemon=True)
            self._thread.start()

    def _held(self) -> int:
        worker_id = self.stack.worker_id(CHAOS_WORKER)
        return 0 if worker_id is None else self.jobs_held(worker_id)

    def _run(self) -> None:
        try:
            deadline = time.monotonic() + self.wait_s
            held = self._held()
            while held == 0 and time.monotonic() < deadline:
                if self._cancel.wait(_CHAOS_POLL_S):
                    break
                held = self._held()
            self.jobs_in_flight = held
            if self._cancel.is_set():
                self.error = "cancelled before the kill"
                return
            if held == 0:
                self.error = (
                    f"worker {CHAOS_WORKER} held no job within {self.wait_s} s, so it was "
                    "never killed"
                )
                return
            self.worker_exit_code = self.stack.kill_worker(CHAOS_WORKER)
            if self._cancel.wait(self.down_s):
                self.error = "cancelled while the worker was down; it was never restarted"
                return
            self.stack.restart_worker(CHAOS_WORKER)
            self.restarted = True
        except Exception as err:  # reported in the results; the run then fails
            logger.exception("Storm chaos failed")
            self.error = f"{type(err).__name__}: {err}"

    def cancel(self) -> None:
        self._cancel.set()

    def join(self) -> None:
        if self._thread is not None:
            self._thread.join()

    @property
    def happened(self) -> bool:
        return (
            self.restarted
            and self.error is None
            and self.jobs_in_flight is not None
            and self.jobs_in_flight > 0
        )


class _Sampler:
    """Samples the run's queue depth on its own thread until stopped."""

    def __init__(
        self, session_factory: sessionmaker[Session], prefix: str, interval_s: float
    ) -> None:
        self._session_factory = session_factory
        self._prefix = prefix
        self._interval_s = interval_s
        self._stop = threading.Event()
        self.samples: list[int] = []
        self.errors = 0
        self._thread = threading.Thread(target=self._run, name="storm-sampler", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                with self._session_factory() as session:
                    depth = StormRepository(session).queue_depth(self._prefix)
                self.samples.append(depth.total)
            except Exception:  # a missed sample only thins the stats
                logger.warning("Storm queue-depth sample failed", exc_info=True)
                self.errors += 1
            self._stop.wait(self._interval_s)

    def stop(self) -> None:
        self._stop.set()
        self._thread.join()


def _wait_for_drain(
    session_factory: sessionmaker[Session], prefix: str, timeout_s: float, poll_s: float
) -> bool:
    """True once no job of the run is pending or processing; False at the timeout."""
    deadline = time.monotonic() + timeout_s
    while True:
        with session_factory() as session:
            if StormRepository(session).queue_depth(prefix).total == 0:
                return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(min(poll_s, max(0.0, deadline - time.monotonic())))


def _new_run_id() -> str:
    # No ':' (the submission ID's separator) and no LIKE wildcards.
    return f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{secrets.token_hex(3)}"


def _latency(values: list[float]) -> LatencyOut:
    if not values:
        return LatencyOut(samples=0, median_s=None, p95_s=None)
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, math.ceil(P95 * len(ordered)) - 1)]
    return LatencyOut(samples=len(values), median_s=statistics.median(ordered), p95_s=p95)


def _synthetic_merge(
    session_factory: sessionmaker[Session], plan: StormPlan, prefix: str
) -> SyntheticMergeOut:
    with session_factory() as session:
        states = EvalRepository(session).report_states(SourceType.SIMULATOR, prefix)
    predicted = {
        int(s.client_submission_id.removeprefix(prefix)): s.incident_id
        for s in states
        if s.incident_id is not None
    }
    scores = pairwise(predicted, plan.truth())
    return SyntheticMergeOut(
        label=SYNTHETIC_LABEL,
        precision=RatioOut.of(scores.precision),
        recall=RatioOut.of(scores.recall),
    )


def run_storm(
    settings: Settings,
    options: StormOptions,
    *,
    database_url: str,
    dataset_dir: Path,
    git: Callable[[], GitState] = lambda: git_state(REPO_DIR),
    say: Say = print,
    parent_env: Mapping[str, str] | None = None,
    dotenv_path: Path | None = DEFAULT_DOTENV,
    results_dir: Path | None = None,
    inputs: StormInputs | None = None,
    stack_factory: StackFactory = StormStack,
    transport: httpx.BaseTransport | None = None,
) -> StormOutcome:
    """Run one storm on `database_url` (already migrated and empty of this run's reports).

    `inputs` is `prepare_storm`'s result when the caller has already made it. The tests
    pass a fake `stack_factory` and an httpx `transport` to run without subprocesses.
    """
    started = time.monotonic()
    run_at = datetime.now(UTC)
    if inputs is None:
        inputs = prepare_storm(settings, options, dataset_dir=dataset_dir)
    git_now = git()
    plan = inputs.plan
    run_id = _new_run_id()
    prefix = run_prefix(run_id)
    run_dir = settings.evals_dir / RUNS_DIR_NAME / run_id
    token = new_simulator_token()
    env = build_storm_env(
        settings,
        database_url=database_url,
        run_dir=run_dir,
        simulator_token=token,
        parent_env=os.environ if parent_env is None else parent_env,
        dotenv_path=dotenv_path,
    )
    say(
        f"Storm {run_id}: {len(plan.reports)} reports in {len(plan.incidents)} incidents, "
        f"{len(plan.resubmits)} resubmits, {options.workers} workers; logs in {run_dir}"
    )
    engine = make_engine(database_url)
    session_factory = make_session_factory(engine)
    chaos: _Chaos | None = None
    try:
        with stack_factory(
            run_dir=run_dir,
            env=env,
            start_timeout_s=settings.storm_start_timeout_s,
            stop_timeout_s=settings.storm_stop_timeout_s,
        ) as stack:
            try:
                base_url = stack.start_api()
                for index in range(1, options.workers + 1):
                    stack.start_worker(index)
                if options.chaos is ChaosMode.KILL_WORKER:
                    chaos = _Chaos(
                        stack=stack,
                        jobs_held=lambda worker_id: _jobs_held(session_factory, prefix, worker_id),
                        trigger_at=max(1, math.ceil(options.chaos_at * len(plan.reports))),
                        down_s=options.chaos_down_s,
                        wait_s=settings.storm_chaos_wait_s,
                    )
                sampler = _Sampler(session_factory, prefix, settings.storm_sample_interval_s)
                sampler.start()
                try:
                    with httpx.Client(
                        base_url=base_url,
                        timeout=settings.storm_request_timeout_s,
                        transport=transport,
                    ) as client:
                        submit_started = time.monotonic()
                        tally = Submitter(
                            client,
                            token,
                            plan,
                            run_id=run_id,
                            content=inputs.content,
                            photos_dir=inputs.photos_dir,
                            concurrency=options.concurrency,
                            speed=options.speed,
                            on_progress=None if chaos is None else chaos.on_progress,
                        ).run()
                        submit_s = time.monotonic() - submit_started
                    if chaos is not None:
                        chaos.join()
                    say(
                        f"Sent {len(tally.accepted)} reports in {submit_s:.1f} s; "
                        "waiting for the queue."
                    )
                    timeout_s = (
                        options.drain_timeout_s
                        if options.drain_timeout_s is not None
                        else drain_timeout_s(settings)
                    )
                    drained = _wait_for_drain(
                        session_factory, prefix, timeout_s, settings.storm_sample_interval_s
                    )
                finally:
                    sampler.stop()
            finally:
                # On any exit (Ctrl-C, a submitter bug), stop the chaos before the stack stops,
                # so it can't restart a worker that nothing would stop.
                if chaos is not None:
                    chaos.cancel()
                    chaos.join()
            log_paths = stack.log_paths()
        # The children are stopped, so the logs are complete.
        cap_hits = count_cap_hits(log_paths)
        with session_factory() as session:
            repo = StormRepository(session)
            repo_results = repo.results(prefix)
            latencies = repo.latencies(prefix)
        synthetic = _synthetic_merge(session_factory, plan, prefix)
    finally:
        engine.dispose()

    report = evaluate(tally, repo_results, cap_hits)
    chaos_failed = options.chaos is not None and (chaos is None or not chaos.happened)
    exit_code = ExitCode.FAILED if chaos_failed else report.exit_code
    results = StormResults(
        run=StormRunInfo(
            run_id=run_id,
            git_sha=git_now.sha,
            dirty=git_now.dirty,
            dataset_version=inputs.dataset_version,
            replay_model=settings.replay_model,
            prompt_version=settings.prompt_version,
            embedding_model=settings.embedding_model,
            seed=plan.seed,
            reports=len(plan.reports),
            incidents=len(plan.incidents),
            pool_items=len(inputs.pool),
            duration_s=options.duration_s,
            speed=options.speed,
            concurrency=options.concurrency,
            workers=options.workers,
            time_scale=options.time_scale,
            resubmit_rate=options.resubmit_rate,
            queue_lease_s=settings.storm_queue_lease_s,
            received_start=plan.params.start,
            run_at=run_at,
            elapsed_s=round(time.monotonic() - started, 3),
        ),
        passed=report.passed and not chaos_failed,
        exit_code=exit_code,
        checks=[
            CheckOut(name=c.name.value, passed=c.passed, details=list(c.details))
            for c in report.checks
        ],
        cache_miss_hashes=list(report.cache_miss_hashes),
        chaos=None if options.chaos is None else _chaos_out(options, chaos),
        stats=_stats(
            tally,
            repo_results,
            submit_s=submit_s,
            latencies=latencies,
            samples=sampler.samples,
            drained=drained,
            synthetic=synthetic,
        ),
    )
    out_dir = results_dir or settings.evals_dir / RESULTS_DIR_NAME
    path = results_path(out_dir, run_at.date(), git_now.sha, RESULTS_SPLIT)
    out_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(results.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return StormOutcome(
        results=results, path=path, plan=plan, report=report, repo_results=repo_results
    )


def _chaos_out(options: StormOptions, chaos: "_Chaos | None") -> ChaosOut:
    mode = options.chaos.value if options.chaos is not None else ""
    if chaos is None:
        return ChaosOut(
            mode=mode,
            at=options.chaos_at,
            down_s=options.chaos_down_s,
            after_report=None,
            jobs_in_flight=None,
            worker_exit_code=None,
            restarted=False,
            error="never set up",
            happened=False,
        )
    return ChaosOut(
        mode=mode,
        at=options.chaos_at,
        down_s=options.chaos_down_s,
        after_report=chaos.after_report,
        jobs_in_flight=chaos.jobs_in_flight,
        worker_exit_code=chaos.worker_exit_code,
        restarted=chaos.restarted,
        error=chaos.error
        if chaos.after_report is not None
        else (
            f"never went off: it waited for {chaos.trigger_at} answered first sends, "
            f"{chaos.answered} were answered"
        ),
        happened=chaos.happened,
    )


def _stats(
    tally: SubmitTally,
    repo_results: StormRepoResults,
    *,
    submit_s: float,
    latencies: list[float],
    samples: list[int],
    drained: bool,
    synthetic: SyntheticMergeOut,
) -> StormStats:
    accepted = len(tally.accepted)
    return StormStats(
        accepted=accepted,
        stored=repo_results.stored_count,
        resubmits_sent=tally.resubmits_sent,
        connection_retries=tally.connection_retries,
        status_counts={str(k): v for k, v in sorted(tally.status_counts.items())},
        submit_s=round(submit_s, 3),
        reports_per_minute=round(accepted / submit_s * 60, 1) if submit_s > 0 else None,
        latency=_latency(latencies),
        queue_depth=QueueDepthOut(samples=len(samples), max=max(samples, default=None)),
        drain_timed_out=not drained,
        synthetic_merge=synthetic,
    )


def render_summary(results: StormResults, path: Path) -> list[str]:
    lines = [f"Storm {results.run.run_id}: {'PASSED' if results.passed else 'FAILED'}"]
    for check in results.checks:
        lines.append(f"  [{'ok' if check.passed else 'FAIL'}] {check.name}")
        lines.extend(f"      {detail}" for detail in check.details)
    if results.chaos is not None:
        c = results.chaos
        lines.append(
            f"  [{'ok' if c.happened else 'FAIL'}] chaos {c.mode}: after report {c.after_report}, "
            f"{c.jobs_in_flight} jobs in flight, "
            f"worker exit {c.worker_exit_code}, "
            f"restarted {c.restarted}" + (f", error: {c.error}" if c.error else "")
        )
    s = results.stats
    merge = s.synthetic_merge
    lines += [
        f"  accepted {s.accepted}, stored {s.stored}, {s.reports_per_minute} reports/min",
        f"  latency median {s.latency.median_s} s, p95 {s.latency.p95_s} s "
        f"({s.latency.samples} samples); max queue depth {s.queue_depth.max}",
        f"  {merge.label} merge precision {merge.precision.value} "
        f"({merge.precision.num}/{merge.precision.den}), recall {merge.recall.value} "
        f"({merge.recall.num}/{merge.recall.den})",
        f"Wrote {path}",
    ]
    return lines


def run_command(
    settings: Settings,
    options: StormOptions,
    *,
    dataset_dir: Path,
    out: TextIO,
    err: TextIO,
) -> int:
    """`storm run`: guard the URL, prepare the plan, a fresh `triage_storm_eval`, the storm."""
    try:
        url = checked_storm_database_url(settings)
    except UnsafeEvalDatabaseError as error:
        print(error, file=err)
        return ExitCode.USAGE
    # Replay never calls a model; the children never get the key either.
    settings = settings.model_copy(update={"gemini_api_key": None})

    def say(line: str) -> None:
        print(line, file=out, flush=True)

    try:
        # Everything that can fail without a database comes first.
        inputs = prepare_storm(settings, options, dataset_dir=dataset_dir)
        drop_database(url, allowed_suffix=EVAL_DATABASE_SUFFIX)
        create_database(url, allowed_suffix=EVAL_DATABASE_SUFFIX)
        migrate_head(url)
        outcome = run_storm(
            settings, options, database_url=url, dataset_dir=dataset_dir, say=say, inputs=inputs
        )
    except (StormAborted, StormStackError) as error:
        print(error, file=err)
        return ExitCode.FAILED
    except GitStateError as error:
        print(error, file=err)
        return ExitCode.USAGE
    for line in render_summary(outcome.results, outcome.path):
        say(line)
    return outcome.exit_code
