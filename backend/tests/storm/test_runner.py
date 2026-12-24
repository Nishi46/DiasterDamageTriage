"""The storm runner's parts that need no subprocess: options, the CLI, the guard, the pool."""

import io
from pathlib import Path

import pytest

from app.evals.exit_codes import ExitCode
from app.evals.validate import report_content_hash
from app.storm.__main__ import main, parse_duration, parse_options
from app.storm.runner import (
    ChaosMode,
    StormAborted,
    StormOptions,
    drain_timeout_s,
    prepare_storm,
)
from tests.evals.cache_helpers import write_cache
from tests.storm.storm_helpers import recorded, storm_dataset, storm_settings


@pytest.mark.parametrize(
    ("raw", "seconds"), [("10m", 600.0), ("2s", 2.0), ("90", 90.0), ("1.5m", 90.0), ("1h", 3600.0)]
)
def test_durations_parse(raw: str, seconds: float) -> None:
    assert parse_duration(raw) == seconds


@pytest.mark.parametrize("raw", ["", "m", "-1s", "0", "10x", "nan"])
def test_bad_durations_are_refused(raw: str) -> None:
    with pytest.raises(ValueError, match="duration"):
        parse_duration(raw)


def test_the_defaults_are_the_planned_storm() -> None:
    options = parse_options(["run"])

    assert options == StormOptions()
    assert (options.reports, options.duration_s, options.seed) == (500, 600.0, 42)
    assert (options.concurrency, options.workers, options.time_scale) == (3, 1, 36.0)
    assert options.resubmit_rate == 0.05
    assert options.chaos is None


def test_every_option_parses() -> None:
    options = parse_options(
        [
            "run",
            "--reports",
            "50",
            "--duration",
            "8s",
            "--seed",
            "7",
            "--speed",
            "4",
            "--concurrency",
            "2",
            "--workers",
            "2",
            "--time-scale",
            "10",
            "--chaos",
            "kill-worker",
            "--chaos-at",
            "0.4",
            "--chaos-down",
            "2s",
            "--resubmit-rate",
            "0.1",
        ]
    )

    assert options == StormOptions(
        reports=50,
        duration_s=8.0,
        seed=7,
        speed=4.0,
        concurrency=2,
        workers=2,
        time_scale=10.0,
        chaos=ChaosMode.KILL_WORKER,
        chaos_at=0.4,
        chaos_down_s=2.0,
        resubmit_rate=0.1,
    )


@pytest.mark.parametrize(
    "argv",
    [
        ["run", "--reports", "0"],
        ["run", "--workers", "0"],
        ["run", "--chaos-at", "1.5"],
        ["run", "--chaos", "unplug-db"],
        ["run", "--resubmit-rate", "2"],
    ],
)
def test_bad_options_exit_with_usage(argv: list[str], tmp_path: Path) -> None:
    err = io.StringIO()

    code = main(argv, settings=storm_settings(tmp_path), out=io.StringIO(), err=err)

    assert code == ExitCode.USAGE


def test_the_command_refuses_the_recorders_database(tmp_path: Path) -> None:
    shared = "postgresql+psycopg://triage:triage@localhost:5435/triage_record_eval"
    settings = storm_settings(tmp_path, storm_database_url=shared, record_database_url=shared)
    err = io.StringIO()

    code = main(["run", "--reports", "5"], settings=settings, out=io.StringIO(), err=err)

    assert code == ExitCode.USAGE
    assert "RECORD_DATABASE_URL" in err.getvalue()


def test_the_drain_timeout_is_three_leases_plus_slack(tmp_path: Path) -> None:
    settings = storm_settings(tmp_path, storm_queue_lease_s=10, storm_drain_extra_s=120)

    assert drain_timeout_s(settings) == 3 * 10 + 120


def test_the_pool_is_the_cached_items_with_a_damage_type(tmp_path: Path) -> None:
    dataset = storm_dataset(tmp_path / "dataset")
    settings = storm_settings(tmp_path)
    typed = [r for r in dataset.reports if r.label.damage_type is not None]
    uncached = typed[0]
    write_cache(dataset.root, dataset.reports, settings, leave_out={uncached.eval_id})

    inputs = prepare_storm(settings, StormOptions(reports=20), dataset_dir=dataset.root)

    pool_ids = {item.eval_id for item in inputs.pool}
    assert pool_ids == {r.eval_id for r in typed} - {uncached.eval_id}
    assert all(item.damage_type is not None for item in inputs.pool)
    assert len(inputs.plan.reports) == 20
    assert {r.content_eval_id for r in inputs.plan.reports} <= pool_ids
    assert set(inputs.content) == pool_ids
    assert inputs.photos_dir == dataset.root / "photos"
    assert inputs.content_hashes[typed[1].eval_id] == report_content_hash(dataset.root, typed[1])


def test_no_cached_content_aborts_before_anything_starts(tmp_path: Path) -> None:
    dataset = storm_dataset(tmp_path / "dataset")
    settings = storm_settings(tmp_path)
    write_cache(
        dataset.root, dataset.reports, settings, leave_out={r.eval_id for r in dataset.reports}
    )

    with pytest.raises(StormAborted, match="cache"):
        prepare_storm(settings, StormOptions(reports=5), dataset_dir=dataset.root)


def test_the_same_seed_gives_the_same_plan(tmp_path: Path) -> None:
    dataset, settings = recorded(tmp_path)
    options = StormOptions(reports=30, seed=3)

    first = prepare_storm(settings, options, dataset_dir=dataset.root).plan
    second = prepare_storm(settings, options, dataset_dir=dataset.root).plan

    assert first == second
