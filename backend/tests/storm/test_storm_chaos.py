"""The chaos storm (marked `storm`, spec edge case 7): SIGKILL the only worker mid-storm,
keep it down, restart it, and lose nothing. Repeated 3 times in one test run. The drain is
capped at 30 s, so a worker that never comes back fails in seconds, not minutes.

The kill waits until worker 1 holds a job, so it lands mid-job. A 3 s lease brings the
killed worker's jobs back quickly. Resubmits run at 10%, half of them within 1 s of the
first send, while it is still being processed (edge case 8).
"""

import signal
from pathlib import Path

import pytest

from app.db.maintenance import migrate_head
from app.evals.exit_codes import ExitCode
from app.storm.runner import ChaosMode, StormOptions, run_storm
from tests.storm.storm_helpers import GIT, parent_env, recorded

pytestmark = pytest.mark.storm

REPEATS = 3
CHAOS_LEASE_S = 3
# A clean chaos run drains within seconds of the restart. The default (3 leases + 120 s)
# would let a worker that never came back hold a failing test for minutes.
CHAOS_DRAIN_S = 30.0
CHAOS = StormOptions(
    reports=50,
    duration_s=8,
    speed=4,
    chaos=ChaosMode.KILL_WORKER,
    chaos_at=0.4,
    chaos_down_s=2,
    resubmit_rate=0.1,
    drain_timeout_s=CHAOS_DRAIN_S,
)


@pytest.fixture
def database_url(scratch_database_url: str) -> str:
    # A fresh database per repeat, so no repeat's incidents are another's merge candidates.
    migrate_head(scratch_database_url)
    return scratch_database_url


@pytest.mark.parametrize("repeat", range(1, REPEATS + 1))
def test_killing_the_worker_loses_nothing(repeat: int, tmp_path: Path, database_url: str) -> None:
    dataset, settings = recorded(tmp_path, storm_queue_lease_s=CHAOS_LEASE_S)

    outcome = run_storm(
        settings,
        CHAOS,
        database_url=database_url,
        dataset_dir=dataset.root,
        git=lambda: GIT,
        say=lambda _line: None,
        parent_env=parent_env(),
        dotenv_path=None,
    )

    results = outcome.results
    chaos = results.chaos
    # The chaos first: if it didn't happen, the checks below only repeat that.
    assert chaos is not None
    assert chaos.restarted and chaos.error is None, chaos
    assert chaos.happened
    assert chaos.after_report is not None and chaos.after_report >= 0.4 * CHAOS.reports
    assert chaos.worker_exit_code == -signal.SIGKILL
    # The kill waits for a claimed, unsettled job, so it lands mid-job (edge case 7).
    assert chaos.jobs_in_flight is not None and chaos.jobs_in_flight >= 1
    assert [(c.name, c.details) for c in outcome.report.checks if not c.passed] == []
    assert outcome.exit_code == ExitCode.OK
    assert results.stats.accepted == results.stats.stored == CHAOS.reports
    assert results.stats.resubmits_sent == round(CHAOS.resubmit_rate * CHAOS.reports)
