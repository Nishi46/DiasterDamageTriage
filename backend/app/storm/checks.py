"""The storm's five checks: pass or fail, with the details that explain a failure.

Pure: it judges the submitter's `SubmitTally` and `StormRepository`'s `StormRepoResults`, and
reads the worker logs for the merge candidate cap (week-2 finding). No database imports.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from app.domain.enums import ExtractionErrorCode
from app.evals.exit_codes import ExitCode
from app.storm.types import StormRepoResults, SubmitTally

# The merge repository's warning when the candidate search is truncated. Matching the verb
# too keeps a line that only names the setting (a config dump) from counting.
CAP_HIT_MARKER = "hit MERGE_MAX_CANDIDATES"


class CheckName(StrEnum):
    ACCEPTED_EQUALS_STORED = "accepted = stored"
    ZERO_LOST = "0 lost"
    ZERO_DUPLICATES = "0 duplicates"
    ZERO_FAILED = "0 failed"
    CAP_NEVER_FIRED = "cap never fired"


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: CheckName
    passed: bool
    details: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class StormReport:
    checks: tuple[CheckResult, ...]
    cache_miss_hashes: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def failed_checks(self) -> tuple[CheckName, ...]:
        return tuple(check.name for check in self.checks if not check.passed)

    @property
    def exit_code(self) -> ExitCode:
        return ExitCode.OK if self.passed else ExitCode.FAILED


def _check(name: CheckName, details: list[str]) -> CheckResult:
    return CheckResult(name=name, passed=not details, details=tuple(details))


def _accepted_equals_stored(tally: SubmitTally, repo: StormRepoResults) -> CheckResult:
    details: list[str] = []
    accepted = tally.accepted_report_ids
    stored = repo.stored_report_ids
    if accepted != stored:
        details.append(f"accepted {len(accepted)} unique reports, stored {len(stored)}")
        details.extend(f"accepted but not stored: {r}" for r in sorted(accepted - stored, key=str))
        details.extend(f"stored but not accepted: {r}" for r in sorted(stored - accepted, key=str))
    if len(tally.accepted) != tally.planned:
        details.append(f"planned {tally.planned} reports, {len(tally.accepted)} were accepted")
    details.extend(
        f"rejected: {r.client_submission_id} ({r.status if r.status is not None else 'no answer'})"
        f": {r.detail}"
        for r in tally.rejections
    )
    details.extend(f"one ID created two rows: {i}" for i in tally.created_twice)
    details.extend(f"one ID answered with two report IDs: {i}" for i in tally.conflicting_ids)
    return _check(CheckName.ACCEPTED_EQUALS_STORED, details)


def _zero_lost(repo: StormRepoResults) -> CheckResult:
    return _check(
        CheckName.ZERO_LOST,
        [
            f"{lost.client_submission_id} (report {lost.report_id}): {lost.done_jobs} done jobs"
            f" {list(lost.job_statuses)}, {lost.active_links} active links"
            for lost in repo.lost
        ],
    )


def _zero_duplicates(repo: StormRepoResults) -> CheckResult:
    found = repo.duplicates
    details = [
        f"dedupe key with more than one job: {key}" for key in found.dedupe_keys_with_many_jobs
    ]
    details += [
        f"report with more than one active link: {r}" for r in found.reports_with_many_links
    ]
    details += [
        f"report with more than one placement event: {r}"
        for r in found.reports_with_many_placements
    ]
    return _check(CheckName.ZERO_DUPLICATES, details)


def _is_cache_miss(error: str | None) -> bool:
    return error is not None and error.startswith(ExtractionErrorCode.REPLAY_CACHE_MISS.value)


def _zero_failed(repo: StormRepoResults) -> CheckResult:
    details = []
    for job in repo.failed:
        if _is_cache_miss(job.error):
            details.append(
                f"{ExtractionErrorCode.REPLAY_CACHE_MISS.value}: content {job.content_hash}"
                f" (report {job.report_id})"
            )
        else:
            details.append(f"report {job.report_id} (content {job.content_hash}): {job.error}")
    return _check(CheckName.ZERO_FAILED, details)


def evaluate(tally: SubmitTally, repo_results: StormRepoResults, cap_hits: int) -> StormReport:
    cap_details = [f"{cap_hits} '{CAP_HIT_MARKER}' warnings in the worker logs"] if cap_hits else []
    misses = sorted(
        {
            job.content_hash
            for job in repo_results.failed
            if _is_cache_miss(job.error) and job.content_hash is not None
        }
    )
    return StormReport(
        checks=(
            _accepted_equals_stored(tally, repo_results),
            _zero_lost(repo_results),
            _zero_duplicates(repo_results),
            _zero_failed(repo_results),
            _check(CheckName.CAP_NEVER_FIRED, cap_details),
        ),
        cache_miss_hashes=tuple(misses),
    )


def count_cap_hits(log_paths: Iterable[Path]) -> int:
    """Lines across the logs where the merge candidate search hit its cap. A missing log
    raises: a check that can't read its evidence must not pass."""
    hits = 0
    for path in log_paths:
        with path.open(encoding="utf-8", errors="replace") as log:
            hits += sum(1 for line in log if CAP_HIT_MARKER in line)
    return hits
