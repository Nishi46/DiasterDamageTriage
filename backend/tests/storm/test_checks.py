"""Task 22: the five storm checks, the cap-log scan and the exit code (pure)."""

import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from app.evals.exit_codes import ExitCode
from app.storm.checks import CheckName, CheckResult, StormReport, count_cap_hits, evaluate
from app.storm.types import (
    DuplicateFindings,
    FailedJob,
    LostReport,
    Rejection,
    StormRepoResults,
    SubmitTally,
)

RUN = "sim:run1"
CAP_LINE = (
    "WARNING app.repositories.merge_repository: "
    "Candidate search for report {} hit MERGE_MAX_CANDIDATES (200)\n"
)


def _clean(n: int = 500) -> tuple[SubmitTally, StormRepoResults]:
    accepted = {f"{RUN}:{i}": uuid.uuid4() for i in range(n)}
    tally = SubmitTally(planned=n, accepted=accepted, status_counts={201: n})
    return tally, StormRepoResults(stored_report_ids=frozenset(accepted.values()))


def _by_name(report: StormReport) -> dict[CheckName, CheckResult]:
    return {check.name: check for check in report.checks}


def test_everything_at_zero_passes_with_exit_0() -> None:
    tally, repo = _clean()
    report = evaluate(tally, repo, cap_hits=0)
    assert [c.name for c in report.checks] == list(CheckName)
    assert all(c.passed for c in report.checks)
    assert report.passed
    assert report.exit_code == ExitCode.OK
    assert report.failed_checks == ()


def test_accepted_500_versus_stored_499_fails_accepted_equals_stored() -> None:
    tally, repo = _clean()
    missing = next(iter(repo.stored_report_ids))
    repo = StormRepoResults(stored_report_ids=repo.stored_report_ids - {missing})
    report = evaluate(tally, repo, cap_hits=0)
    check = _by_name(report)[CheckName.ACCEPTED_EQUALS_STORED]
    assert not check.passed
    assert any("500" in d and "499" in d for d in check.details)
    assert any(str(missing) in d for d in check.details)
    assert report.exit_code == ExitCode.FAILED
    assert report.failed_checks == (CheckName.ACCEPTED_EQUALS_STORED,)


def test_a_stored_report_nobody_accepted_fails() -> None:
    tally, repo = _clean(10)
    extra = uuid.uuid4()
    repo = StormRepoResults(stored_report_ids=repo.stored_report_ids | {extra})
    check = _by_name(evaluate(tally, repo, cap_hits=0))[CheckName.ACCEPTED_EQUALS_STORED]
    assert not check.passed
    assert any(str(extra) in d for d in check.details)


@pytest.mark.parametrize(
    "change",
    [
        {"rejections": (Rejection(f"{RUN}:3", 500, "boom"),)},
        {"created_twice": (f"{RUN}:4",)},
        {"conflicting_ids": (f"{RUN}:5",)},
    ],
    ids=["rejected", "created-twice", "conflicting"],
)
def test_client_side_trouble_fails_accepted_equals_stored(change: dict[str, Any]) -> None:
    tally, repo = _clean(10)
    tally = replace(tally, **change)
    check = _by_name(evaluate(tally, repo, cap_hits=0))[CheckName.ACCEPTED_EQUALS_STORED]
    assert not check.passed
    assert any(f"{RUN}:" in d for d in check.details)


def test_a_planned_report_never_accepted_fails() -> None:
    tally, repo = _clean(10)
    tally = SubmitTally(planned=11, accepted=tally.accepted)
    check = _by_name(evaluate(tally, repo, cap_hits=0))[CheckName.ACCEPTED_EQUALS_STORED]
    assert not check.passed


def test_a_lost_report_fails_zero_lost() -> None:
    tally, repo = _clean(10)
    report_id = next(iter(repo.stored_report_ids))
    lost = LostReport(report_id, f"{RUN}:1", done_jobs=0, active_links=0, job_statuses=("pending",))
    repo = StormRepoResults(stored_report_ids=repo.stored_report_ids, lost=(lost,))
    report = evaluate(tally, repo, cap_hits=0)
    check = _by_name(report)[CheckName.ZERO_LOST]
    assert not check.passed
    assert any(f"{RUN}:1" in d and "pending" in d for d in check.details)
    assert report.failed_checks == (CheckName.ZERO_LOST,)


@pytest.mark.parametrize(
    "findings",
    [
        DuplicateFindings(dedupe_keys_with_many_jobs=("report:abc",)),
        DuplicateFindings(reports_with_many_links=(uuid.UUID(int=1),)),
        DuplicateFindings(reports_with_many_placements=(uuid.UUID(int=2),)),
    ],
    ids=["jobs", "links", "placements"],
)
def test_any_duplicate_fails_zero_duplicates(findings: DuplicateFindings) -> None:
    tally, repo = _clean(10)
    repo = StormRepoResults(stored_report_ids=repo.stored_report_ids, duplicates=findings)
    report = evaluate(tally, repo, cap_hits=0)
    check = _by_name(report)[CheckName.ZERO_DUPLICATES]
    assert not check.passed
    assert len(check.details) == 1
    assert report.failed_checks == (CheckName.ZERO_DUPLICATES,)


def test_a_failed_job_fails_zero_failed_and_a_cache_miss_names_its_hash() -> None:
    tally, repo = _clean(10)
    failed = (
        FailedJob(uuid.UUID(int=7), "a" * 64, "REPLAY_CACHE_MISS: no cached extraction"),
        FailedJob(uuid.UUID(int=8), "b" * 64, "MODEL_TIMEOUT: slow"),
    )
    repo = StormRepoResults(stored_report_ids=repo.stored_report_ids, failed=failed)
    report = evaluate(tally, repo, cap_hits=0)
    check = _by_name(report)[CheckName.ZERO_FAILED]
    assert not check.passed
    details = check.details
    assert any("REPLAY_CACHE_MISS" in d and "a" * 64 in d for d in details)
    assert any("b" * 64 in d for d in details)
    assert report.cache_miss_hashes == ("a" * 64,)
    assert report.exit_code == ExitCode.FAILED


def test_one_cap_hit_fails_cap_never_fired(tmp_path: Path) -> None:
    tally, repo = _clean(10)
    report = evaluate(tally, repo, cap_hits=1)
    assert report.failed_checks == (CheckName.CAP_NEVER_FIRED,)
    assert report.exit_code == ExitCode.FAILED


def test_count_cap_hits_reads_every_log(tmp_path: Path) -> None:
    worker1 = tmp_path / "worker-1.log"
    worker2 = tmp_path / "worker-2.log"
    worker1.write_text("INFO started\n" + CAP_LINE.format(uuid.uuid4()) + "INFO done\n")
    worker2.write_text(CAP_LINE.format(uuid.uuid4()) + CAP_LINE.format(uuid.uuid4()))
    assert count_cap_hits([worker1, worker2]) == 3
    assert count_cap_hits([]) == 0


def test_a_log_line_mentioning_the_setting_without_hitting_it_does_not_count(
    tmp_path: Path,
) -> None:
    log = tmp_path / "worker-1.log"
    log.write_text("INFO MERGE_MAX_CANDIDATES=200\n\xff binary noise\n")
    assert count_cap_hits([log]) == 0


def test_every_failure_is_listed_together() -> None:
    tally, repo = _clean(10)
    repo = StormRepoResults(
        stored_report_ids=frozenset(),
        duplicates=DuplicateFindings(reports_with_many_links=(uuid.UUID(int=1),)),
    )
    report = evaluate(tally, repo, cap_hits=2)
    assert set(report.failed_checks) == {
        CheckName.ACCEPTED_EQUALS_STORED,
        CheckName.ZERO_DUPLICATES,
        CheckName.CAP_NEVER_FIRED,
    }
    assert report.exit_code == ExitCode.FAILED
