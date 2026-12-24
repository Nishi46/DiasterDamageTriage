"""`evals tune`: a threshold grid on the dev split; the best recall with precision ≥ 0.90."""

import io
import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine

from app.config import Settings
from app.evals import tune as tune_module
from app.evals.dataset import Split
from app.evals.exit_codes import ExitCode
from app.evals.metrics import Ratio
from app.evals.results import GitState, RatioResult
from app.evals.run import EvalAborted, EvalDatabase, check_dataset
from app.evals.tune import (
    FULL_GRID,
    SMALL_GRID,
    Grid,
    GridPoint,
    PointResult,
    choose,
    tune_command,
    tune_eval,
    tune_path,
)
from tests.evals.cache_helpers import write_cache
from tests.evals.helpers import RELAXED, BuiltDataset, build_dataset

GIT = GitState(sha="abcdef0123456789abcdef0123456789abcdef01", dirty=False)


@pytest.fixture
def dataset(tmp_path: Path) -> BuiltDataset:
    built = build_dataset(tmp_path / "dataset")
    built.rewrite(
        reports=[
            r if r.text is None else r.model_copy(update={"text": f"{r.text} ({r.eval_id})"})
            for r in built.reports
        ]
    )
    return built


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    fields: dict[str, Any] = {
        "replay_cache_dir": tmp_path / "cache",
        "evals_dir": tmp_path / "evals",
        "intake_passcode": None,
    }
    fields.update(overrides)
    return Settings(_env_file=None, **fields)


class SpyDatabase(EvalDatabase):
    def __init__(self, engine: Engine) -> None:
        super().__init__(engine)
        self.resets = 0

    def reset(self) -> None:
        self.resets += 1
        super().reset()


def _tune(settings: Settings, dataset: BuiltDataset, database: EvalDatabase, grid: Grid) -> Any:
    return tune_eval(
        settings,
        grid,
        dataset_dir=dataset.root,
        database=database,
        minimums=RELAXED,
        git=lambda: GIT,
        say=lambda line: None,
    )


def _point(distance: float, similarity: float, window: float, p: Ratio, r: Ratio) -> PointResult:
    return PointResult(
        point=GridPoint(
            merge_max_distance_m=distance,
            merge_min_similarity=similarity,
            merge_time_window_h=window,
        ),
        precision=RatioResult.of(p),
        recall=RatioResult.of(r),
    )


def test_the_full_grid_has_168_points_and_small_has_4() -> None:
    assert len(FULL_GRID.points()) == 168
    assert len(SMALL_GRID.points()) == 4
    similarities = sorted({p.merge_min_similarity for p in FULL_GRID.points()})
    assert similarities == [0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9]


def test_choose_takes_the_best_recall_above_the_precision_floor() -> None:
    results = [
        _point(50, 0.8, 12, Ratio(9, 10), Ratio(6, 10)),
        _point(300, 0.6, 24, Ratio(8, 10), Ratio(10, 10)),  # best recall, precision too low
        _point(150, 0.7, 12, Ratio(19, 20), Ratio(8, 10)),
        _point(100, 0.7, 12, Ratio(0, 0), Ratio(0, 10)),  # no predicted pairs: n/a
    ]

    chosen = choose(results)

    assert chosen is not None
    assert chosen.point.merge_max_distance_m == 150


def test_choose_breaks_ties_conservatively() -> None:
    tie = (Ratio(1, 1), Ratio(4, 5))
    results = [
        _point(150, 0.7, 12, *tie),
        _point(100, 0.7, 24, *tie),
        _point(100, 0.8, 24, *tie),
        _point(100, 0.8, 6, *tie),
    ]

    chosen = choose(results)

    # Smaller distance, then higher similarity, then shorter window.
    assert chosen is not None
    assert chosen.point == GridPoint(
        merge_max_distance_m=100, merge_min_similarity=0.8, merge_time_window_h=6
    )


def test_choose_returns_none_when_nothing_reaches_the_floor() -> None:
    assert choose([_point(50, 0.8, 12, Ratio(8, 10), Ratio(1, 1))]) is None
    assert choose([]) is None


def test_tiny_grid_picks_the_smaller_distance_and_lists_every_point(
    tmp_path: Path, dataset: BuiltDataset, db_engine: Engine
) -> None:
    settings = _settings(tmp_path)
    write_cache(dataset.root, dataset.reports, settings)
    grid = Grid(distances_m=(50, 150), similarities=(0.7,), windows_h=(12,))
    database = SpyDatabase(db_engine)

    outcome = _tune(settings, dataset, database, grid)

    assert outcome.exit_code == ExitCode.OK
    # Both points merge every dev duplicate (recall 1, precision 1), so the tie goes to 50 m.
    chosen = outcome.results.chosen
    assert chosen is not None and chosen.point.merge_max_distance_m == 50
    raw = json.loads(outcome.path.read_text())
    assert [p["point"]["merge_max_distance_m"] for p in raw["grid"]] == [50, 150]
    assert all(set(p["precision"]) == {"num", "den", "value"} for p in raw["grid"])
    assert raw["run"]["split"] == "dev"
    assert outcome.path == tune_path(
        settings.evals_dir / "results", outcome.results.run.run_at.date()
    )
    assert database.resets == 2  # a clean database for each point
    # Tuning never edits settings.
    assert settings.merge_max_distance_m == Settings(_env_file=None).merge_max_distance_m


def test_a_grid_where_nothing_reaches_the_floor_exits_1(
    tmp_path: Path, dataset: BuiltDataset, db_engine: Engine
) -> None:
    settings = _settings(tmp_path)
    # Every report looks alike, so 500 m merges the underpass with the flooded street 440 m
    # away: 4 right pairs and 2 wrong ones, precision 0.67.
    write_cache(dataset.root, dataset.reports, settings, group=lambda r: "everything")
    grid = Grid(distances_m=(500,), similarities=(0.6,), windows_h=(24,))

    outcome = _tune(settings, dataset, EvalDatabase(db_engine), grid)

    assert outcome.results.chosen is None
    assert outcome.exit_code == ExitCode.FAILED
    (point,) = outcome.results.grid
    assert point.precision.value is not None and point.precision.value < 0.9
    assert json.loads(outcome.path.read_text())["chosen"] is None


def test_cli_tune_refuses_the_test_split(tmp_path: Path) -> None:
    from app.evals.__main__ import main

    err = io.StringIO()
    code = main(
        ["tune", "--split", "test"], settings=_settings(tmp_path), out=io.StringIO(), err=err
    )

    assert code == ExitCode.USAGE
    assert "dev" in err.getvalue()


def test_cli_tune_refuses_an_unsafe_database_before_connecting(tmp_path: Path) -> None:
    from app.evals.__main__ import main

    settings = _settings(tmp_path).model_copy(
        update={"eval_database_url": _settings(tmp_path).test_database_url}
    )
    err = io.StringIO()

    code = main(["tune", "--grid", "small"], settings=settings, out=io.StringIO(), err=err)

    assert code == ExitCode.USAGE
    assert "_eval" in err.getvalue()


def test_a_test_split_cache_miss_also_stops_tuning(
    tmp_path: Path, dataset: BuiltDataset, db_engine: Engine
) -> None:
    # The precheck covers the whole dataset, so the unseen test split must be recorded too.
    settings = _settings(tmp_path)
    write_cache(dataset.root, dataset.reports, settings, leave_out={"r004"})
    assert next(r for r in dataset.reports if r.eval_id == "r004").split is Split.TEST
    grid = Grid(distances_m=(50,), similarities=(0.7,), windows_h=(12,))

    with pytest.raises(EvalAborted, match="r004"):
        _tune(settings, dataset, SpyDatabase(db_engine), grid)


def test_tune_command_validates_the_dataset_once(
    tmp_path: Path,
    dataset: BuiltDataset,
    scratch_eval_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _settings(tmp_path, eval_database_url=scratch_eval_url)
    write_cache(dataset.root, dataset.reports, settings)
    checks: list[Path] = []
    real_check = check_dataset

    def counting_check(*args: Any, **kwargs: Any) -> Any:
        checks.append(args[1])
        return real_check(*args, **kwargs)

    monkeypatch.setattr(tune_module, "check_dataset", counting_check)
    monkeypatch.setattr(tune_module, "git_state", lambda _repo: GIT)
    err = io.StringIO()

    code = tune_command(
        settings,
        Grid(distances_m=(50,), similarities=(0.7,), windows_h=(12,)),
        dataset_dir=dataset.root,
        minimums=RELAXED,
        out=io.StringIO(),
        err=err,
    )

    assert code == ExitCode.OK, err.getvalue()
    assert checks == [dataset.root]


def test_cli_tune_refuses_the_recorders_database(tmp_path: Path) -> None:
    from app.evals.__main__ import main

    base = _settings(tmp_path)
    settings = base.model_copy(update={"eval_database_url": base.record_database_url})
    err = io.StringIO()

    code = main(["tune", "--grid", "small"], settings=settings, out=io.StringIO(), err=err)

    assert code == ExitCode.USAGE
    assert "RECORD_DATABASE_URL" in err.getvalue()
