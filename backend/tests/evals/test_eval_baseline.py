"""The baseline gate: the test split must not fall behind `evals/results/baseline.json`.

`test_the_test_split_holds_the_baseline` is marked `eval`, so a plain `uv run pytest` leaves
it out; `make test-evals` runs it. It replays the committed dataset and cache through the same
harness as `evals run --split test`, on the test database, and fails on any regression
`results.compare` reports: a rate more than 2 points down, the median location error more than
10% up, or any unexpected failure or cap hit. The targets are printed, never enforced.

The other tests check the gate itself on the small fixture dataset and run by default.
"""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import Engine

from app.config import Settings
from app.evals.__main__ import COVERAGE_MINIMUMS, DATASET_DIR_NAME
from app.evals.dataset import REPORTS_FILE, DatasetReport, Split
from app.evals.results import GitState, Regression, compare, git_state, load
from app.evals.run import REPO_DIR, RESULTS_DIR_NAME, EvalDatabase, RunOptions, run_eval
from app.evals.validate import CoverageMinimums
from tests.evals.cache_helpers import write_cache
from tests.evals.helpers import RELAXED, BuiltDataset, build_dataset

BASELINE_FILE = "baseline.json"
GIT = GitState(sha="abcdef0123456789abcdef0123456789abcdef01", dirty=False)
MOVED_TO_TEST = frozenset({"r001", "r002", "r003"})
PRECISION_RAISE = 0.03  # 3 points: over the 2-point tolerance


def baseline_regressions(
    settings: Settings,
    database: EvalDatabase,
    *,
    results_dir: Path,
    minimums: CoverageMinimums,
    git: Callable[[], GitState] = lambda: git_state(REPO_DIR),
) -> list[Regression]:
    """Replay the test split and compare it with the committed baseline."""
    baseline = load(settings.evals_dir / RESULTS_DIR_NAME / BASELINE_FILE)
    outcome = run_eval(
        settings.model_copy(update={"gemini_api_key": None}),
        RunOptions(split=Split.TEST),
        dataset_dir=settings.evals_dir / DATASET_DIR_NAME,
        database=database,
        minimums=minimums,
        say=lambda line: None,
        results_dir=results_dir,
        git=git,
    )
    print(outcome.paths[1].read_text(encoding="utf-8"))  # the summary, with its targets column
    return compare(baseline, outcome.results)


def _missing_inputs(settings: Settings) -> str | None:
    for path in (
        settings.evals_dir / DATASET_DIR_NAME / REPORTS_FILE,
        settings.evals_dir / RESULTS_DIR_NAME / BASELINE_FILE,
    ):
        if not path.exists():
            return f"{path} doesn't exist yet (see evals/dataset/README.md)"
    return None


@pytest.mark.eval
def test_the_test_split_holds_the_baseline(db_engine: Engine, tmp_path: Path) -> None:
    settings = Settings()
    reason = _missing_inputs(settings)
    if reason is not None:
        pytest.skip(reason)

    regressions = baseline_regressions(
        settings,
        EvalDatabase(db_engine),
        results_dir=tmp_path / "results",
        minimums=COVERAGE_MINIMUMS,
    )

    assert regressions == [], "\n".join(r.message for r in regressions)


# --- the gate itself, on the fixture dataset ---


@pytest.fixture
def dataset(tmp_path: Path) -> BuiltDataset:
    built = build_dataset(tmp_path / "evals" / DATASET_DIR_NAME)
    # The fixture's test split has no duplicates, so precision would be n/a there. Move one whole
    # incident (r001 to r003, which share a split) into it.
    built.rewrite(
        reports=[
            _distinct(r).model_copy(
                update={"split": Split.TEST} if r.eval_id in MOVED_TO_TEST else {}
            )
            for r in built.reports
        ]
    )
    return built


def _distinct(report: DatasetReport) -> DatasetReport:
    if report.text is None:
        return report
    return report.model_copy(update={"text": f"{report.text} ({report.eval_id})"})


def _fixture_settings(dataset: BuiltDataset) -> Settings:
    evals_dir = dataset.root.parent
    settings = Settings(
        _env_file=None,
        replay_cache_dir=evals_dir / "cache",
        evals_dir=evals_dir,
        intake_passcode=None,
    )
    write_cache(dataset.root, dataset.reports, settings)
    return settings


def _accept_baseline(settings: Settings, database: EvalDatabase, tmp_path: Path) -> Path:
    """Run the test split once and keep it as the baseline, like the user does (U5)."""
    outcome = run_eval(
        settings,
        RunOptions(split=Split.TEST),
        dataset_dir=settings.evals_dir / DATASET_DIR_NAME,
        database=database,
        minimums=RELAXED,
        git=lambda: GIT,
        say=lambda line: None,
        results_dir=tmp_path / "accepted",
    )
    baseline = settings.evals_dir / RESULTS_DIR_NAME / BASELINE_FILE
    baseline.parent.mkdir(parents=True, exist_ok=True)
    baseline.write_text(outcome.paths[0].read_text(encoding="utf-8"), encoding="utf-8")
    return baseline


def _gate(settings: Settings, database: EvalDatabase, tmp_path: Path) -> list[Regression]:
    return baseline_regressions(
        settings,
        database,
        results_dir=tmp_path / "gate",
        minimums=RELAXED,
        git=lambda: GIT,
    )


def test_the_gate_passes_against_its_own_baseline(
    tmp_path: Path, dataset: BuiltDataset, db_engine: Engine
) -> None:
    settings = _fixture_settings(dataset)
    database = EvalDatabase(db_engine)
    _accept_baseline(settings, database, tmp_path)

    assert _gate(settings, database, tmp_path) == []
    # The gate writes its run outside evals/results, which holds only the baseline.
    assert sorted(p.name for p in (settings.evals_dir / RESULTS_DIR_NAME).iterdir()) == [
        BASELINE_FILE
    ]


def test_the_gate_fails_when_the_baseline_precision_is_3_points_higher(
    tmp_path: Path, dataset: BuiltDataset, db_engine: Engine
) -> None:
    settings = _fixture_settings(dataset)
    database = EvalDatabase(db_engine)
    baseline = _accept_baseline(settings, database, tmp_path)
    raw = json.loads(baseline.read_text())
    raw["metrics"]["merge_precision"]["value"] += PRECISION_RAISE
    baseline.write_text(json.dumps(raw))

    regressions = _gate(settings, database, tmp_path)

    assert [r.metric for r in regressions] == ["merge_precision"]


def test_the_gate_skips_until_the_dataset_and_baseline_exist(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, evals_dir=tmp_path / "evals")

    assert REPORTS_FILE in (_missing_inputs(settings) or "")
    (tmp_path / "evals" / DATASET_DIR_NAME).mkdir(parents=True)
    (tmp_path / "evals" / DATASET_DIR_NAME / REPORTS_FILE).write_text("")
    assert BASELINE_FILE in (_missing_inputs(settings) or "")
