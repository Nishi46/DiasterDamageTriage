"""`evals run` (composition root): replay one split and write its results file.

1. Validate the dataset (including `dataset_version`), load the cache and check that every
   item has a recorded answer or a recorded failure. Any problem stops the run before a
   database is touched. The check covers the whole dataset, not only the chosen split, so a
   dev item with no recording also stops a `--split test` run (and tune, the same way): the
   safe choice, since the cache is meant to be complete.
2. On a clean database (`triage_eval`, dropped, re-created and migrated by `run_command`),
   submit the split in the fixed order through the replay harness and measure it.
3. D11: urgent-in-top-k again over the same rank keys with the single-report cap applied.
4. `--orders N`: N seeded shuffles of the submission order, each on a clean database; each
   report keeps its own `received_at`. The headline numbers are always the fixed order's.
5. Write `evals/results/<date>-<sha7>-<split>-replay.json` and `.md`.

Replay only: no API key, so no model can be called. The run fails (exit 1) when it finds an
unexpected extraction failure or a candidate-cap hit, the two numbers that must be 0.
"""

import hashlib
import random
import statistics
import tempfile
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, TextIO

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.maintenance import (
    BACKEND_DIR,
    EVAL_DATABASE_SUFFIX,
    UnsafeEvalDatabaseError,
    check_eval_database_url,
    create_database,
    drop_database,
    migrate_head,
    truncate_all,
)
from app.db.session import make_engine, make_session_factory
from app.domain.enums import LocationSource
from app.domain.geo import LonLat
from app.evals.dataset import (
    REPORTS_FILE,
    DatasetError,
    DatasetReport,
    Split,
    load_reports,
    read_dataset_version,
)
from app.evals.exit_codes import ExitCode
from app.evals.harness import RECEIVED_BASE, EvalHarness, FinalState, canonical_order, precheck
from app.evals.metrics import (
    Ratio,
    ReportPrediction,
    apply_single_report_cap,
    confidence_table,
    location_error,
    map_to_truth,
    pairwise,
    type_accuracy,
    urgent_in_top,
)
from app.evals.record import FailuresFileError, read_failures
from app.evals.results import (
    EvalMetrics,
    EvalResults,
    GitState,
    GitStateError,
    RunInfo,
    Spread,
    Thresholds,
    git_state,
    render_markdown,
    write,
)
from app.evals.validate import CoverageMinimums, Level, validate
from app.extraction.replay_cache import ReplayCache, ReplayCacheError, cache_file_name

RESULTS_DIR_NAME: Final = "results"
REPO_DIR: Final = BACKEND_DIR.parent
# D11's default cap (week-3 plan); `--single-report-cap` overrides it.
DEFAULT_SINGLE_REPORT_CAP: Final = 60
# The metrics `--orders` reports a spread for.
SPREAD_METRICS: Final = (
    "merge_precision",
    "merge_recall",
    "type_accuracy",
    "urgent_in_top",
    "urgent_in_top_capped",
    "location_median_m",
)

Say = Callable[[str], None]


class EvalAborted(RuntimeError):
    """The run stopped before submitting anything. The message says what to fix."""


@dataclass(frozen=True, slots=True)
class RunOptions:
    split: Split | None  # None = every split ("all")
    orders: int = 0
    single_report_cap: int = DEFAULT_SINGLE_REPORT_CAP

    @property
    def split_name(self) -> str:
        return "all" if self.split is None else self.split.value


class EvalDatabase:
    """The database a run measures in. `reset` empties it before each pass; the command
    hands over a freshly migrated `_eval` database, the tests the truncated test one."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.session_factory: sessionmaker[Session] = make_session_factory(engine)

    def reset(self) -> None:
        truncate_all(self.engine)


@dataclass(frozen=True)
class RunOutcome:
    results: EvalResults
    paths: tuple[Path, Path]

    @property
    def exit_code(self) -> ExitCode:
        m = self.results.metrics
        return ExitCode.FAILED if m.unexpected_failures or m.cap_hits else ExitCode.OK


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes() if path.is_file() else b"").hexdigest()


def _predictions(state: FinalState) -> list[ReportPrediction]:
    return [
        ReportPrediction(
            truth=r.item.label.damage_type,
            predicted=None if r.state.extraction is None else r.state.extraction.damage_type,
            confidence=None if r.state.extraction is None else r.state.extraction.confidence,
        )
        for r in state.reports
    ]


def gps_true_points(state: FinalState, mapping: dict[uuid.UUID, str]) -> dict[uuid.UUID, LonLat]:
    """Each predicted incident with at least one GPS report, and its mapped true point."""
    true_points = {
        r.item.label.true_incident_id: LonLat(lon=r.item.label.true_lon, lat=r.item.label.true_lat)
        for r in state.reports
    }
    with_gps = {
        r.state.incident_id
        for r in state.reports
        if r.state.incident_id is not None and r.item.location_source is LocationSource.GPS
    }
    return {
        incident: true_points[mapping[incident]] for incident in with_gps if incident in mapping
    }


def measure(
    state: FinalState,
    distances: Callable[[dict[uuid.UUID, LonLat]], dict[uuid.UUID, float | None]],
    *,
    min_confidence: float,
    single_report_cap: int,
    recorded_failures: frozenset[str],
) -> EvalMetrics:
    """Every metric of one pass. `distances` measures centroids against true points."""
    predicted = {
        r.item.eval_id: r.state.incident_id
        for r in state.reports
        if r.state.incident_id is not None
    }
    truth = {r.item.eval_id: r.item.label.true_incident_id for r in state.reports}
    received = {r.item.eval_id: r.state.received_at for r in state.reports}
    mapping = map_to_truth(predicted, truth, received)
    urgent = {r.item.label.true_incident_id for r in state.reports if r.item.label.urgent}
    capped_keys = apply_single_report_cap(
        state.rank_keys, state.report_counts, cap=single_report_cap
    )
    measured = distances(gps_true_points(state, mapping))
    cases = _predictions(state)
    failures = state.failure_split(recorded_failures)
    return EvalMetrics.build(
        merge=pairwise(predicted, truth),
        types=type_accuracy(cases, min_confidence=min_confidence),
        urgent=urgent_in_top(state.rank_keys, mapping, urgent),
        urgent_capped=urgent_in_top(capped_keys, mapping, urgent),
        single_report_cap=single_report_cap,
        location=location_error([d for d in measured.values() if d is not None]),
        extraction_failures=Ratio(failures.recorded + failures.unexpected, len(state.reports)),
        recorded_model_failures=failures.recorded,
        unexpected_failures=failures.unexpected,
        confidence=confidence_table(cases, min_confidence=min_confidence),
        cap_hits=state.cap_hits,
    )


def _spread_values(metrics: EvalMetrics) -> dict[str, float | None]:
    return {
        "merge_precision": metrics.merge_precision.value,
        "merge_recall": metrics.merge_recall.value,
        "type_accuracy": metrics.type_accuracy.value,
        "urgent_in_top": metrics.urgent_in_top.score.value,
        "urgent_in_top_capped": metrics.urgent_in_top_capped.score.value,
        "location_median_m": metrics.location_error.median_m,
    }


def spreads(passes: Sequence[EvalMetrics]) -> dict[str, Spread]:
    result = {}
    for name in SPREAD_METRICS:
        values = [v for m in passes if (v := _spread_values(m)[name]) is not None]
        if not values:
            result[name] = Spread(mean=None, min=None, max=None)
            continue
        low, high = min(values), max(values)
        # fmean of equal values can land a rounding error outside them; keep min ≤ mean ≤ max.
        result[name] = Spread(mean=min(max(statistics.fmean(values), low), high), min=low, max=high)
    return result


# The dataset's items and the recorded failures, from `check_dataset`.
CheckedDataset = tuple[list[DatasetReport], frozenset[str]]


def check_dataset(
    settings: Settings,
    dataset_dir: Path,
    minimums: CoverageMinimums,
) -> CheckedDataset:
    """Everything that can stop the run without a database. Returns the items and the
    recorded failures."""
    problems = [
        p
        for p in validate(dataset_dir, bbox=settings.town_bbox, minimums=minimums)
        if p.level is Level.ERROR
    ]
    if problems:
        listed = "\n".join(f"  {p.code} {p.where} {p.message}" for p in problems)
        raise EvalAborted(f"The dataset doesn't validate; nothing was submitted:\n{listed}")
    try:
        cache = ReplayCache.load(
            settings.replay_cache_dir,
            prompt_version=settings.prompt_version,
            model=settings.replay_model,
            embedding_model=settings.embedding_model,
        )
        recorded_failures = read_failures(
            settings.replay_cache_dir,
            model=settings.replay_model,
            prompt_version=settings.prompt_version,
        )
        items = load_reports(dataset_dir / REPORTS_FILE)
    except (ReplayCacheError, FailuresFileError, DatasetError) as err:
        raise EvalAborted(str(err)) from err
    misses = precheck(dataset_dir, items, cache, recorded_failures)
    if misses:
        listed = "\n".join(f"  {m.eval_id} {m.content_hash}" for m in misses)
        raise EvalAborted(
            f"{len(misses)} reports have no recorded answer and no recorded failure; nothing "
            f"was submitted. Run `python -m app.evals record` first:\n{listed}"
        )
    return items, recorded_failures


def one_pass(
    settings: Settings,
    database: EvalDatabase,
    *,
    dataset_dir: Path,
    items: list[DatasetReport],
    order: list[DatasetReport] | None,
    options: RunOptions,
    recorded_failures: frozenset[str],
) -> EvalMetrics:
    database.reset()
    with (
        tempfile.TemporaryDirectory(prefix="eval-media-") as media_dir,
        EvalHarness.for_replay(
            settings, database.session_factory, dataset_dir=dataset_dir, media_dir=Path(media_dir)
        ) as harness,
    ):
        state = harness.run(items, order=order)
        return measure(
            state,
            harness.centroid_distances,
            min_confidence=settings.extraction_min_confidence,
            single_report_cap=options.single_report_cap,
            recorded_failures=recorded_failures,
        )


def run_eval(
    settings: Settings,
    options: RunOptions,
    *,
    dataset_dir: Path,
    database: EvalDatabase,
    minimums: CoverageMinimums,
    git: Callable[[], GitState] = lambda: git_state(REPO_DIR),
    say: Say = print,
    results_dir: Path | None = None,
    checked: CheckedDataset | None = None,
) -> RunOutcome:
    """`results_dir` defaults to EVALS_DIR/results; the baseline gate writes elsewhere.
    `checked` is `check_dataset`'s result when the caller has already run it."""
    started = time.monotonic()
    if checked is None:
        checked = check_dataset(settings, dataset_dir, minimums)
    all_items, recorded_failures = checked
    items = [i for i in all_items if options.split in (None, i.split)]
    if not items:
        raise EvalAborted(f"The {options.split_name} split has no reports.")
    git_now = git()
    say(f"Replaying {len(items)} reports of the {options.split_name} split.")

    def measure_order(order: list[DatasetReport] | None) -> EvalMetrics:
        return one_pass(
            settings,
            database,
            dataset_dir=dataset_dir,
            items=items,
            order=order,
            options=options,
            recorded_failures=recorded_failures,
        )

    metrics = measure_order(None)
    seeds = list(range(1, options.orders + 1))
    shuffled_passes = []
    for seed in seeds:
        order = canonical_order(items)
        random.Random(seed).shuffle(order)
        say(f"Shuffled order {seed} of {len(seeds)}.")
        shuffled_passes.append(measure_order(order))

    results = EvalResults(
        run=RunInfo(
            git_sha=git_now.sha,
            dirty=git_now.dirty,
            dataset_version=read_dataset_version(dataset_dir) or "",
            split=options.split_name,
            replay_model=settings.replay_model,
            prompt_version=settings.prompt_version,
            embedding_model=settings.embedding_model,
            thresholds=Thresholds(
                merge_max_distance_m=settings.merge_max_distance_m,
                merge_min_similarity=settings.merge_min_similarity,
                merge_time_window_h=settings.merge_time_window_h,
                extraction_min_confidence=settings.extraction_min_confidence,
            ),
            rules_sha256=sha256_file(settings.priority_rules_path),
            cache_sha256=sha256_file(
                settings.replay_cache_dir
                / cache_file_name(settings.replay_model, settings.prompt_version)
            ),
            received_base=RECEIVED_BASE,
            order_seeds=seeds,
            run_at=datetime.now(UTC),
            duration_s=round(time.monotonic() - started, 3),
        ),
        metrics=metrics,
        orders=spreads(shuffled_passes) if shuffled_passes else None,
    )
    paths = write(results, results_dir or settings.evals_dir / RESULTS_DIR_NAME)
    return RunOutcome(results=results, paths=paths)


def run_command(
    settings: Settings,
    options: RunOptions,
    *,
    dataset_dir: Path,
    minimums: CoverageMinimums,
    out: TextIO,
    err: TextIO,
) -> int:
    """`evals run`: guard the URL, then a fresh `triage_eval`, then `run_eval`."""
    url = settings.eval_database_url
    try:
        check_eval_database_url(
            url,
            database_url=settings.database_url,
            test_database_url=settings.test_database_url,
            record_database_url=settings.record_database_url,
        )
    except UnsafeEvalDatabaseError as error:
        print(error, file=err)
        return ExitCode.USAGE
    # Replay never calls a model; scrubbing the key makes sure of it.
    settings = settings.model_copy(update={"gemini_api_key": None})

    def say(line: str) -> None:
        print(line, file=out)

    engine: Engine | None = None
    try:
        # Validation needs no database, so a broken dataset never costs a re-created one.
        checked = check_dataset(settings, dataset_dir, minimums)
        drop_database(url, allowed_suffix=EVAL_DATABASE_SUFFIX)
        create_database(url, allowed_suffix=EVAL_DATABASE_SUFFIX)
        migrate_head(url)
        engine = make_engine(url)
        outcome = run_eval(
            settings,
            options,
            dataset_dir=dataset_dir,
            database=EvalDatabase(engine),
            minimums=minimums,
            say=say,
            checked=checked,
        )
    except EvalAborted as error:
        print(error, file=err)
        return ExitCode.FAILED
    except GitStateError as error:
        print(error, file=err)
        return ExitCode.USAGE
    finally:
        if engine is not None:
            engine.dispose()
    say(render_markdown(outcome.results))
    say(f"Wrote {outcome.paths[0]} and {outcome.paths[1]}")
    return outcome.exit_code
