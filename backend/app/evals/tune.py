"""`evals tune` (composition root): search the merge thresholds on the dev split.

Every grid point replays the dev split through the same harness as `evals run`, on one
`_eval` database migrated once and emptied between points. The choice is the highest merge
recall among points with precision ≥ 0.90; ties go to the conservative values (smaller
distance, then higher similarity, then shorter window). If no point reaches 0.90, nothing is
chosen and the command exits 1. It writes `evals/results/<date>-tune.json` with every point
and never edits settings: copying the chosen values into the defaults is the user's call.

The test split is never tuned on, so its numbers stay an honest measure. It must still be
recorded: the precheck covers the whole dataset, so a test item with no recording stops
tuning too.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Final, TextIO

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine

from app.config import Settings
from app.db.maintenance import (
    EVAL_DATABASE_SUFFIX,
    UnsafeEvalDatabaseError,
    check_eval_database_url,
    create_database,
    drop_database,
    migrate_head,
)
from app.db.session import make_engine
from app.evals.dataset import Split, read_dataset_version
from app.evals.exit_codes import ExitCode
from app.evals.results import GitState, GitStateError, RatioResult, git_state
from app.evals.run import (
    REPO_DIR,
    RESULTS_DIR_NAME,
    CheckedDataset,
    EvalAborted,
    EvalDatabase,
    RunOptions,
    check_dataset,
    one_pass,
    sha256_file,
)
from app.evals.validate import CoverageMinimums
from app.extraction.replay_cache import cache_file_name

# The spec's precision floor for a usable threshold set.
PRECISION_FLOOR: Final = 0.90
_SIMILARITY_DECIMALS: Final = 2

Say = Callable[[str], None]


@dataclass(frozen=True, slots=True)
class Grid:
    distances_m: tuple[float, ...]
    similarities: tuple[float, ...]
    windows_h: tuple[float, ...]

    def points(self) -> list["GridPoint"]:
        return [
            GridPoint(merge_max_distance_m=d, merge_min_similarity=s, merge_time_window_h=w)
            for d in self.distances_m
            for s in self.similarities
            for w in self.windows_h
        ]


# The plan's grid: 6 distances x 7 similarities (0.60 to 0.90 by 0.05) x 4 windows = 168.
FULL_GRID: Final = Grid(
    distances_m=(50, 75, 100, 150, 200, 300),
    similarities=tuple(round(0.60 + 0.05 * i, _SIMILARITY_DECIMALS) for i in range(7)),
    windows_h=(3, 6, 12, 24),
)
# 2 x 2 x 1, for trying the command quickly.
SMALL_GRID: Final = Grid(distances_m=(100, 150), similarities=(0.70, 0.80), windows_h=(12,))
GRIDS: Final = {"full": FULL_GRID, "small": SMALL_GRID}

_MODEL = ConfigDict(extra="forbid", frozen=True)


class GridPoint(BaseModel):
    model_config = _MODEL

    merge_max_distance_m: float
    merge_min_similarity: float
    merge_time_window_h: float


class PointResult(BaseModel):
    model_config = _MODEL

    point: GridPoint
    precision: RatioResult
    recall: RatioResult


class TuneRun(BaseModel):
    model_config = _MODEL

    git_sha: str
    dirty: bool
    dataset_version: str
    split: str
    replay_model: str
    prompt_version: str
    embedding_model: str
    extraction_min_confidence: float
    rules_sha256: str
    cache_sha256: str
    precision_floor: float
    run_at: datetime
    duration_s: float


class TuneResults(BaseModel):
    model_config = _MODEL

    run: TuneRun
    grid: list[PointResult]
    chosen: PointResult | None


def choose(results: Sequence[PointResult]) -> PointResult | None:
    """Highest recall with precision ≥ the floor; ties to the conservative thresholds."""
    eligible = [
        r
        for r in results
        if r.precision.value is not None
        and r.precision.value >= PRECISION_FLOOR
        and r.recall.value is not None
    ]

    def preference(r: PointResult) -> tuple[float, float, float, float]:
        p = r.point
        return (
            r.recall.value or 0.0,
            -p.merge_max_distance_m,
            p.merge_min_similarity,
            -p.merge_time_window_h,
        )

    return max(eligible, key=preference, default=None)


def tune_path(results_dir: Path, run_date: date) -> Path:
    return results_dir / f"{run_date.isoformat()}-tune.json"


@dataclass(frozen=True)
class TuneOutcome:
    results: TuneResults
    path: Path

    @property
    def exit_code(self) -> ExitCode:
        return ExitCode.OK if self.results.chosen is not None else ExitCode.FAILED


def tune_eval(
    settings: Settings,
    grid: Grid,
    *,
    dataset_dir: Path,
    database: EvalDatabase,
    minimums: CoverageMinimums,
    git: Callable[[], GitState] = lambda: git_state(REPO_DIR),
    say: Say = print,
    checked: CheckedDataset | None = None,
) -> TuneOutcome:
    """`checked` is `check_dataset`'s result when the caller has already run it."""
    started = time.monotonic()
    if checked is None:
        checked = check_dataset(settings, dataset_dir, minimums)
    all_items, recorded_failures = checked
    items = [i for i in all_items if i.split is Split.DEV]
    if not items:
        raise EvalAborted("The dev split has no reports.")
    git_now = git()
    points = grid.points()
    options = RunOptions(split=Split.DEV)
    results: list[PointResult] = []
    for number, point in enumerate(points, start=1):
        point_settings = settings.model_copy(update=point.model_dump())
        metrics = one_pass(
            point_settings,
            database,
            dataset_dir=dataset_dir,
            items=items,
            order=None,
            options=options,
            recorded_failures=recorded_failures,
        )
        result = PointResult(
            point=point, precision=metrics.merge_precision, recall=metrics.merge_recall
        )
        results.append(result)
        say(
            f"{number}/{len(points)}: {point.merge_max_distance_m:g} m, similarity "
            f"{point.merge_min_similarity:g}, {point.merge_time_window_h:g} h: precision "
            f"{_fmt(result.precision)}, recall {_fmt(result.recall)}"
        )
    tuned = TuneResults(
        run=TuneRun(
            git_sha=git_now.sha,
            dirty=git_now.dirty,
            dataset_version=read_dataset_version(dataset_dir) or "",
            split=Split.DEV.value,
            replay_model=settings.replay_model,
            prompt_version=settings.prompt_version,
            embedding_model=settings.embedding_model,
            extraction_min_confidence=settings.extraction_min_confidence,
            rules_sha256=sha256_file(settings.priority_rules_path),
            cache_sha256=sha256_file(
                settings.replay_cache_dir
                / cache_file_name(settings.replay_model, settings.prompt_version)
            ),
            precision_floor=PRECISION_FLOOR,
            run_at=datetime.now(UTC),
            duration_s=round(time.monotonic() - started, 3),
        ),
        grid=results,
        chosen=choose(results),
    )
    results_dir = settings.evals_dir / RESULTS_DIR_NAME
    results_dir.mkdir(parents=True, exist_ok=True)
    path = tune_path(results_dir, tuned.run.run_at.date())
    path.write_text(tuned.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return TuneOutcome(results=tuned, path=path)


def _fmt(ratio: RatioResult) -> str:
    return "n/a" if ratio.value is None else f"{ratio.value:.3f} ({ratio.num}/{ratio.den})"


def tune_command(
    settings: Settings,
    grid: Grid,
    *,
    dataset_dir: Path,
    minimums: CoverageMinimums,
    out: TextIO,
    err: TextIO,
) -> int:
    """`evals tune`: guard the URL, validate, then one fresh `triage_eval` for the grid."""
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
    settings = settings.model_copy(update={"gemini_api_key": None})

    def say(line: str) -> None:
        print(line, file=out)

    engine: Engine | None = None
    try:
        checked = check_dataset(settings, dataset_dir, minimums)
        drop_database(url, allowed_suffix=EVAL_DATABASE_SUFFIX)
        create_database(url, allowed_suffix=EVAL_DATABASE_SUFFIX)
        migrate_head(url)
        engine = make_engine(url)
        outcome = tune_eval(
            settings,
            grid,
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
    chosen = outcome.results.chosen
    if chosen is None:
        say(f"No grid point reached precision {PRECISION_FLOOR:.2f}; nothing chosen.")
    else:
        p = chosen.point
        say(
            f"Chosen: MERGE_MAX_DISTANCE_M={p.merge_max_distance_m:g} "
            f"MERGE_MIN_SIMILARITY={p.merge_min_similarity:g} "
            f"MERGE_TIME_WINDOW_H={p.merge_time_window_h:g} (precision "
            f"{_fmt(chosen.precision)}, recall {_fmt(chosen.recall)}). Copy them into the "
            "settings defaults by hand if you accept them."
        )
    say(f"Wrote {outcome.path}")
    return outcome.exit_code
