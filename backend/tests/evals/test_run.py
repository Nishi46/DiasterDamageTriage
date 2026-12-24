"""`evals run`: validate, precheck, replay a split through the harness, measure, write."""

import io
import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.evals import run as run_module
from app.evals.dataset import Split, dump_reports
from app.evals.exit_codes import ExitCode
from app.evals.harness import RECEIVED_BASE
from app.evals.results import GitState, load, results_path
from app.evals.run import (
    SPREAD_METRICS,
    EvalAborted,
    EvalDatabase,
    RunOptions,
    run_command,
    run_eval,
)
from app.models.reports import Report
from tests.evals.cache_helpers import write_cache
from tests.evals.helpers import RELAXED, BuiltDataset, build_dataset

GIT = GitState(sha="abcdef0123456789abcdef0123456789abcdef01", dirty=False)


@pytest.fixture
def dataset(tmp_path: Path) -> BuiltDataset:
    built = build_dataset(tmp_path / "dataset")
    # Every report gets its own text, so no two share a content hash (and an answer).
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


@pytest.fixture
def settings(tmp_path: Path, dataset: BuiltDataset) -> Settings:
    settings = _settings(tmp_path)
    write_cache(dataset.root, dataset.reports, settings)
    return settings


class SpyDatabase(EvalDatabase):
    def __init__(self, engine: Engine) -> None:
        super().__init__(engine)
        self.resets = 0

    def reset(self) -> None:
        self.resets += 1
        super().reset()


def _run(
    settings: Settings,
    dataset: BuiltDataset,
    database: EvalDatabase,
    *,
    split: Split | None = None,
    **options: Any,
) -> Any:
    return run_eval(
        settings,
        RunOptions(split=split, **options),
        dataset_dir=dataset.root,
        database=database,
        minimums=RELAXED,
        git=lambda: GIT,
        say=lambda line: None,
    )


def _reports(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Report)) or 0


def test_results_file_has_every_metric_and_the_run_facts(
    settings: Settings, dataset: BuiltDataset, db_engine: Engine
) -> None:
    outcome = _run(settings, dataset, EvalDatabase(db_engine))

    json_path, md_path = outcome.paths
    assert json_path == results_path(
        settings.evals_dir / "results", outcome.results.run.run_at.date(), GIT.sha, "all"
    )
    assert md_path.exists()
    raw = json.loads(json_path.read_text())
    results = load(json_path)
    m, run = results.metrics, results.run

    for name in (
        "merge_precision",
        "merge_recall",
        "type_accuracy",
        "no_damage_unclassified",
        "extraction_failures",
        "below_confidence",
    ):
        assert set(raw["metrics"][name]) == {"num", "den", "value"}, name
    # The three reports of one tree and the two of one underpass merge; nothing else does.
    assert (m.merge_precision.num, m.merge_precision.den) == (4, 4)
    assert (m.merge_recall.num, m.merge_recall.den) == (4, 4)
    assert (m.type_accuracy.num, m.type_accuracy.den) == (len(dataset.reports),) * 2
    assert m.no_damage_unclassified.num == m.no_damage_unclassified.den == 1
    # Two urgent incidents in the split: the denominator is min(10, 2, open incidents).
    assert m.urgent_in_top.score.den == 2
    assert m.urgent_in_top_capped.score.den == 2
    assert m.single_report_cap == 60
    assert m.location_error.n > 0
    assert m.location_error.median_m is not None and m.location_error.median_m < 50
    assert (m.unexpected_failures, m.recorded_model_failures, m.cap_hits) == (0, 0, 0)

    assert run.git_sha == GIT.sha and run.dirty is False
    assert run.split == "all"
    assert run.dataset_version == (dataset.root / "dataset_version").read_text().strip()
    assert len(run.rules_sha256) == 64 and len(run.cache_sha256) == 64
    assert run.thresholds.merge_max_distance_m == settings.merge_max_distance_m
    assert run.thresholds.extraction_min_confidence == settings.extraction_min_confidence
    assert run.received_base == RECEIVED_BASE
    assert run.replay_model == settings.replay_model
    assert run.order_seeds == []
    assert results.orders is None


def test_split_submits_only_that_split(
    settings: Settings, dataset: BuiltDataset, db_engine: Engine, session: Session
) -> None:
    outcome = _run(settings, dataset, EvalDatabase(db_engine), split=Split.TEST)

    test_reports = [r for r in dataset.reports if r.split is Split.TEST]
    assert outcome.results.metrics.type_accuracy.den == len(test_reports)
    assert outcome.results.run.split == "test"
    assert _reports(session) == len(test_reports)


def test_orders_reports_mean_min_max(
    settings: Settings, dataset: BuiltDataset, db_engine: Engine
) -> None:
    database = SpyDatabase(db_engine)

    outcome = _run(settings, dataset, database, orders=3)

    results = outcome.results
    assert results.run.order_seeds == [1, 2, 3]
    assert results.orders is not None
    assert set(results.orders) == set(SPREAD_METRICS)
    for name, spread in results.orders.items():
        if spread.mean is None:
            continue
        assert spread.min is not None and spread.max is not None, name
        assert spread.min <= spread.mean <= spread.max, name
    # A clean database for the fixed order and for each shuffle.
    assert database.resets == 4


def test_a_stale_dataset_version_aborts_before_any_database_work(
    settings: Settings, dataset: BuiltDataset, db_engine: Engine, session: Session
) -> None:
    dump_reports(dataset.root / "reports.jsonl", dataset.reports[:-1])  # not re-stamped
    database = SpyDatabase(db_engine)

    with pytest.raises(EvalAborted) as aborted:
        _run(settings, dataset, database)

    assert "dataset_version" in str(aborted.value)
    assert database.resets == 0
    assert _reports(session) == 0
    assert not (settings.evals_dir / "results").exists()


def test_a_cache_miss_aborts_before_submitting_and_names_the_item(
    tmp_path: Path, dataset: BuiltDataset, db_engine: Engine, session: Session
) -> None:
    settings = _settings(tmp_path)
    write_cache(dataset.root, dataset.reports, settings, leave_out={"r004"})
    database = SpyDatabase(db_engine)

    with pytest.raises(EvalAborted) as aborted:
        _run(settings, dataset, database)

    assert "r004" in str(aborted.value)
    assert "record" in str(aborted.value)
    assert database.resets == 0
    assert _reports(session) == 0


def test_a_recorded_failure_is_counted_not_aborted(
    tmp_path: Path, dataset: BuiltDataset, db_engine: Engine
) -> None:
    from app.evals.record import FailureLine, failures_file_name
    from app.evals.validate import report_content_hash

    settings = _settings(tmp_path)
    write_cache(dataset.root, dataset.reports, settings, leave_out={"r004"})
    r004 = next(r for r in dataset.reports if r.eval_id == "r004")
    line = FailureLine(
        content_hash=report_content_hash(dataset.root, r004),
        eval_id="r004",
        model=settings.replay_model,
        prompt_version=settings.prompt_version,
        error_code="SAFETY_BLOCKED",
        recorded_at=RECEIVED_BASE,
    )
    path = settings.replay_cache_dir / failures_file_name(
        settings.replay_model, settings.prompt_version
    )
    path.write_text(line.model_dump_json() + "\n")

    outcome = _run(settings, dataset, EvalDatabase(db_engine))

    m = outcome.results.metrics
    assert (m.recorded_model_failures, m.unexpected_failures) == (1, 0)
    assert m.extraction_failures.num == 1
    assert outcome.exit_code == ExitCode.OK


def test_cap_hits_fail_the_run(tmp_path: Path, dataset: BuiltDataset, db_engine: Engine) -> None:
    settings = _settings(tmp_path, merge_max_candidates=1)
    write_cache(dataset.root, dataset.reports, settings)

    outcome = _run(settings, dataset, EvalDatabase(db_engine))

    assert outcome.results.metrics.cap_hits > 0
    assert outcome.exit_code == ExitCode.FAILED


def test_cli_run_refuses_an_unsafe_database_before_connecting(tmp_path: Path) -> None:
    from app.evals.__main__ import main

    settings = _settings(tmp_path).model_copy(
        update={"eval_database_url": _settings(tmp_path).test_database_url}
    )
    err = io.StringIO()

    code = main(["run", "--split", "dev"], settings=settings, out=io.StringIO(), err=err)

    assert code == ExitCode.USAGE
    assert "_eval" in err.getvalue()


def test_cli_run_rejects_negative_orders(tmp_path: Path) -> None:
    from app.evals.__main__ import main

    code = main(
        ["run", "--split", "dev", "--orders", "-1"],
        settings=_settings(tmp_path),
        out=io.StringIO(),
        err=io.StringIO(),
    )

    assert code == ExitCode.USAGE


def test_a_dev_cache_miss_also_stops_a_test_split_run(
    tmp_path: Path, dataset: BuiltDataset, db_engine: Engine
) -> None:
    # The precheck covers the whole dataset, whichever split runs: the safe choice.
    settings = _settings(tmp_path)
    write_cache(dataset.root, dataset.reports, settings, leave_out={"r001"})
    assert next(r for r in dataset.reports if r.eval_id == "r001").split is Split.DEV

    with pytest.raises(EvalAborted, match="r001"):
        _run(settings, dataset, SpyDatabase(db_engine), split=Split.TEST)


def test_run_command_validates_the_dataset_once(
    settings: Settings,
    dataset: BuiltDataset,
    scratch_eval_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checks: list[Path] = []
    real_check = run_module.check_dataset

    def counting_check(*args: Any, **kwargs: Any) -> Any:
        checks.append(args[1])
        return real_check(*args, **kwargs)

    monkeypatch.setattr(run_module, "check_dataset", counting_check)
    monkeypatch.setattr(run_module, "git_state", lambda _repo: GIT)
    err = io.StringIO()

    code = run_command(
        settings.model_copy(update={"eval_database_url": scratch_eval_url}),
        RunOptions(split=Split.DEV),
        dataset_dir=dataset.root,
        minimums=RELAXED,
        out=io.StringIO(),
        err=err,
    )

    assert code == ExitCode.OK, err.getvalue()
    assert checks == [dataset.root]


def test_cli_run_refuses_the_recorders_database(tmp_path: Path) -> None:
    from app.evals.__main__ import main

    base = _settings(tmp_path)
    settings = base.model_copy(update={"eval_database_url": base.record_database_url})
    err = io.StringIO()

    code = main(["run", "--split", "dev"], settings=settings, out=io.StringIO(), err=err)

    assert code == ExitCode.USAGE
    assert "RECORD_DATABASE_URL" in err.getvalue()
