"""The storm end to end (marked `storm`): real api and worker subprocesses on a scratch
database, the fixture dataset and its recorded cache, and the real submitter over HTTP."""

import json
import time
from pathlib import Path

import pytest

from app.config import Settings
from app.db.maintenance import migrate_head
from app.evals.exit_codes import ExitCode
from app.extraction.replay_cache import cache_file_name
from app.storm.checks import CheckName
from app.storm.runner import StormInputs, StormOptions, StormOutcome, prepare_storm, run_storm
from tests.evals.helpers import BuiltDataset
from tests.storm.storm_helpers import GIT, parent_env, recorded

pytestmark = pytest.mark.storm

# Short and fast: 50 first sends in 2 s of real time, the slow resubmits within ~10 s.
QUICK = StormOptions(reports=50, duration_s=8, speed=4)


@pytest.fixture
def database_url(scratch_database_url: str) -> str:
    migrate_head(scratch_database_url)
    return scratch_database_url


def run(
    settings: Settings,
    dataset: BuiltDataset,
    database_url: str,
    options: StormOptions,
    inputs: StormInputs | None = None,
) -> StormOutcome:
    return run_storm(
        settings,
        options,
        database_url=database_url,
        dataset_dir=dataset.root,
        git=lambda: GIT,
        say=lambda _line: None,
        parent_env=parent_env(),
        dotenv_path=None,
        inputs=inputs,
    )


def test_a_50_report_storm_passes_every_check(tmp_path: Path, database_url: str) -> None:
    dataset, settings = recorded(tmp_path)

    outcome = run(settings, dataset, database_url, QUICK)

    assert [c.details for c in outcome.report.checks if not c.passed] == []
    assert outcome.exit_code == ExitCode.OK
    expected = (
        settings.evals_dir
        / "results"
        / f"{outcome.results.run.run_at.date()}-abcdef0-storm-replay.json"
    )
    assert outcome.path == expected
    saved = json.loads(expected.read_text())
    assert saved["passed"] is True
    assert {c["name"] for c in saved["checks"]} == {name.value for name in CheckName}
    stats = saved["stats"]
    assert stats["accepted"] == stats["stored"] == 50
    assert stats["latency"]["samples"] == 50
    assert stats["latency"]["median_s"] is not None
    assert stats["queue_depth"]["samples"] > 0
    assert stats["synthetic_merge"]["label"] == "storm (synthetic)"
    assert saved["run"]["incidents"] == len(outcome.plan.incidents)
    assert saved["chaos"] is None


def test_a_planted_cache_miss_fails_and_lists_its_hash(tmp_path: Path, database_url: str) -> None:
    dataset, settings = recorded(tmp_path)
    options = StormOptions(reports=20, duration_s=4, speed=4, resubmit_rate=0)
    inputs = prepare_storm(settings, options, dataset_dir=dataset.root)
    missing = inputs.content_hashes[inputs.plan.reports[0].content_eval_id]
    cache_file = settings.replay_cache_dir / cache_file_name(
        settings.replay_model, settings.prompt_version
    )
    lines = cache_file.read_text().splitlines(keepends=True)
    cache_file.write_text("".join(line for line in lines if missing not in line))

    outcome = run(settings, dataset, database_url, options, inputs=inputs)

    assert outcome.exit_code == ExitCode.FAILED
    assert CheckName.ZERO_FAILED in outcome.report.failed_checks
    assert outcome.report.cache_miss_hashes == (missing,)
    saved = json.loads(outcome.path.read_text())
    assert saved["cache_miss_hashes"] == [missing]


def test_a_stuck_queue_is_reported_as_lost_not_hung(tmp_path: Path, database_url: str) -> None:
    dataset, settings = recorded(tmp_path)
    # No worker at all, so every job stays pending until the drain gives up.
    options = StormOptions(reports=10, duration_s=1, resubmit_rate=0, workers=0, drain_timeout_s=2)
    started = time.monotonic()

    outcome = run(settings, dataset, database_url, options)

    assert time.monotonic() - started < settings.storm_start_timeout_s
    assert outcome.exit_code == ExitCode.FAILED
    assert CheckName.ZERO_LOST in outcome.report.failed_checks
    assert len(outcome.repo_results.lost) == 10
    assert all(lost.job_statuses == ("pending",) for lost in outcome.repo_results.lost)
    assert outcome.results.stats.drain_timed_out is True
