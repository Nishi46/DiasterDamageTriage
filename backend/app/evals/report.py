"""`evals report --readme` (Feature 11 task 4.2): find the results files and update the README.

Reads files only (no database, no git). The files it uses:

- `evals/results/baseline.json`, the accepted test-split run, when present;
- the `*-all-replay.json` whose git SHA matches the baseline's (U9), when present;
- the newest `*-storm-replay.json` with at least 500 reports, when present.

The baseline row links the run file named like `results_path(baseline)` when it is there,
else `baseline.json`. In CI the checkout holds only committed files, so `--check` fails
whenever the README cites a number no committed file backs.
"""

import difflib
import os
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import Final

from pydantic import ValidationError

from app.evals.readme import (
    STORM_REPORTS_REQUIRED,
    ResultLinks,
    StormSummary,
    render_results,
    replace_between_markers,
)
from app.evals.results import RESULTS_MODE, EvalResults, load, results_path

BASELINE_FILE: Final = "baseline.json"
ALL_SPLIT: Final = "all"
ALL_SPLIT_GLOB: Final = f"*-{ALL_SPLIT}-replay.json"
STORM_GLOB: Final = "*-storm-replay.json"


class ResultsFileError(RuntimeError):
    """A results file that can't be read; the message names it."""


@dataclass(frozen=True, slots=True)
class ReadmeUpdate:
    current: str
    updated: str

    @property
    def changed(self) -> bool:
        return self.current != self.updated

    def diff(self, name: str) -> str:
        return "".join(
            difflib.unified_diff(
                self.current.splitlines(keepends=True),
                self.updated.splitlines(keepends=True),
                fromfile=f"{name} (committed)",
                tofile=f"{name} (from the results files)",
            )
        )


def _load_eval(path: Path) -> EvalResults:
    try:
        return load(path)
    except (OSError, ValidationError) as err:
        raise ResultsFileError(f"Can't read the results file {path}: {err}") from err


def _load_storm(path: Path) -> StormSummary:
    try:
        return StormSummary.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as err:
        raise ResultsFileError(f"Can't read the storm results file {path}: {err}") from err


BASELINE_SPLIT: Final = "test"


def _load_baseline(path: Path) -> EvalResults:
    """The accepted baseline must be a test-split replay; anything else is refused."""
    baseline = _load_eval(path)
    run = baseline.run
    if run.split != BASELINE_SPLIT or run.mode != RESULTS_MODE:
        raise ResultsFileError(
            f"{path} must be a {BASELINE_SPLIT!r} split run in {RESULTS_MODE!r} mode; it is a "
            f"{run.split!r} split run in {run.mode!r} mode. Copy a test-split replay results "
            "file to baseline.json."
        )
    return baseline


def _baseline_link(results_dir: Path, baseline: EvalResults) -> Path:
    run = baseline.run
    run_file = results_path(
        results_dir, run.run_at.astimezone(UTC).date(), run.git_sha, run.split, run.mode
    )
    return run_file if run_file.is_file() else results_dir / BASELINE_FILE


def _all_split(results_dir: Path, baseline: EvalResults) -> tuple[EvalResults, Path] | None:
    matches = [
        (results, path)
        for path in sorted(results_dir.glob(ALL_SPLIT_GLOB))
        for results in [_load_eval(path)]
        if results.run.split == ALL_SPLIT and results.run.git_sha == baseline.run.git_sha
    ]
    return max(matches, key=lambda match: match[0].run.run_at, default=None)


def _storm(results_dir: Path) -> tuple[StormSummary, Path] | None:
    matches = [
        (storm, path)
        for path in sorted(results_dir.glob(STORM_GLOB))
        for storm in [_load_storm(path)]
        if storm.run.reports >= STORM_REPORTS_REQUIRED
    ]
    return max(matches, key=lambda match: match[0].run.run_at, default=None)


def _relative(path: Path, readme: Path) -> str:
    return Path(os.path.relpath(path, readme.parent)).as_posix()


def build_results(results_dir: Path, readme: Path) -> str:
    """The table for `readme`, from the files in `results_dir`."""
    baseline_path = results_dir / BASELINE_FILE
    baseline = _load_baseline(baseline_path) if baseline_path.is_file() else None
    all_split = None if baseline is None else _all_split(results_dir, baseline)
    storm = _storm(results_dir) if results_dir.is_dir() else None
    links = ResultLinks(
        baseline=None
        if baseline is None
        else _relative(_baseline_link(results_dir, baseline), readme),
        all_split=None if all_split is None else _relative(all_split[1], readme),
        storm=None if storm is None else _relative(storm[1], readme),
    )
    return render_results(
        baseline,
        None if storm is None else storm[0],
        all_split=None if all_split is None else all_split[0],
        links=links,
    )


def write_readme(readme: Path, update: ReadmeUpdate) -> None:
    readme.write_bytes(update.updated.encode("utf-8"))


def readme_update(results_dir: Path, readme: Path) -> ReadmeUpdate:
    """The README as it is and as the results files say it should be. Raises `MarkerError`
    for bad markers and `ResultsFileError` for an unreadable results file."""
    current = readme.read_bytes().decode("utf-8")  # bytes, so line endings stay as they are
    return ReadmeUpdate(
        current=current,
        updated=replace_between_markers(current, build_results(results_dir, readme)),
    )
