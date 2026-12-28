"""The README's results table (Feature 11 task 4.1). Pure: no database, no files.

`render_results` turns the committed results files into one row per scope measure. A row
with no file behind it reads "not measured"; a target never fills a value cell, because the
targets have their own column. `replace_between_markers` swaps only the text between the
two results markers, so the rest of the README stays byte for byte as written.
`python -m app.evals report --readme` (`__main__`) finds the files and writes the README.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Final

from pydantic import BaseModel, ConfigDict, StrictBool

from app.evals.results import EvalResults, RatioResult
from app.storm.checks import CheckName

START_MARKER: Final = "<!-- results:start -->"
END_MARKER: Final = "<!-- results:end -->"
NOT_MEASURED: Final = "not measured"
# A 500-report storm whose run failed any check: its lost count isn't reported as a result.
STORM_FAILED: Final = "run failed (see file)"
EMPTY: Final = "-"
# The scope's measure is a 500-report replay; a smaller storm doesn't count for it.
STORM_REPORTS_REQUIRED: Final = 500
_PERCENT: Final = 100

MERGE_PRECISION: Final = "Merge precision (pairwise)"
MERGE_RECALL: Final = "Merge recall (pairwise)"
TYPE_ACCURACY: Final = "Damage type accuracy"
URGENT: Final = "Urgent incidents in the top 10"
URGENT_ALL: Final = "Urgent incidents in the top 10, all split"
# Exactly what `metrics.location_error` measures (`run.gps_true_points`).
LOCATION: Final = (
    "Median location error: incident centroid to its true point, for incidents with a GPS report"
)
LOST: Final = "Lost reports in a 500-report replay"

# The scope's targets, shown only in the Target column: goals, never results.
TARGETS: Final = {
    MERGE_PRECISION: "≥ 90%",
    MERGE_RECALL: "≥ 80%",
    TYPE_ACCURACY: "≥ 85%",
    URGENT: "9 of 10",
    URGENT_ALL: "9 of 10",
    LOCATION: "< 50 m",
    LOST: "0 lost",
}

HEADER: Final = ("Measure", "Result", "Count", "Reports", "Split", "Date", "File", "Target")


class MarkerError(ValueError):
    """The README doesn't have exactly one start marker followed by one end marker."""


# --- the storm results file, read loosely ---

_LOOSE = ConfigDict(extra="ignore", frozen=True)


class StormRunSummary(BaseModel):
    model_config = _LOOSE

    git_sha: str
    reports: int
    run_at: datetime


class StormCheckSummary(BaseModel):
    model_config = _LOOSE

    name: str
    passed: bool
    details: list[str]


class StormSummary(BaseModel):
    """The few fields of a `*-storm-replay.json` (`app.storm.runner.StormResults`) the table
    needs. Extra fields are ignored, so this module never imports the runner."""

    model_config = _LOOSE

    run: StormRunSummary
    # Strict, and a file without it counts as failed: only a run that passed fills the row.
    passed: StrictBool = False
    checks: list[StormCheckSummary]

    @property
    def lost(self) -> int | None:
        """Reports lost, from the "0 lost" check (one detail line per lost report); None if
        the file has no such check."""
        for check in self.checks:
            if check.name == CheckName.ZERO_LOST.value:
                return 0 if check.passed else len(check.details)
        return None


@dataclass(frozen=True, slots=True)
class ResultLinks:
    """Each results file's path relative to the README, or None when there is none."""

    baseline: str | None = None
    all_split: str | None = None
    storm: str | None = None


# --- rendering ---


@dataclass(frozen=True, slots=True)
class _Row:
    measure: str
    result: str = NOT_MEASURED
    count: str = EMPTY
    reports: str = EMPTY
    split: str = EMPTY
    date: str = EMPTY
    file: str = EMPTY

    def cells(self) -> tuple[str, ...]:
        return (
            self.measure,
            self.result,
            self.count,
            self.reports,
            self.split,
            self.date,
            self.file,
            TARGETS[self.measure],
        )


def _utc_date(moment: datetime) -> str:
    return moment.astimezone(UTC).date().isoformat()


def _link(path: str | None) -> str:
    return EMPTY if path is None else f"[{PurePosixPath(path).name}]({path})"


def _percent(ratio: RatioResult) -> str:
    return "n/a" if ratio.value is None else f"{ratio.value * _PERCENT:.1f}%"


def _rate_row(measure: str, ratio: RatioResult, results: EvalResults, link: str | None) -> _Row:
    return _Row(
        measure=measure,
        result=_percent(ratio),
        count=f"{ratio.num}/{ratio.den}",
        reports=str(results.metrics.extraction_failures.den),  # every report in the split
        split=results.run.split,
        date=_utc_date(results.run.run_at),
        file=_link(link),
    )


def _baseline_rows(baseline: EvalResults | None, link: str | None) -> list[_Row]:
    if baseline is None:
        return [_Row(m) for m in (MERGE_PRECISION, MERGE_RECALL, TYPE_ACCURACY, URGENT, LOCATION)]
    m = baseline.metrics
    location = m.location_error
    return [
        _rate_row(MERGE_PRECISION, m.merge_precision, baseline, link),
        _rate_row(MERGE_RECALL, m.merge_recall, baseline, link),
        _rate_row(TYPE_ACCURACY, m.type_accuracy, baseline, link),
        _rate_row(URGENT, m.urgent_in_top.score, baseline, link),
        _Row(
            measure=LOCATION,
            result="n/a" if location.median_m is None else f"{location.median_m:.1f} m",
            count=f"{location.n} incidents",
            reports=str(m.extraction_failures.den),
            split=baseline.run.split,
            date=_utc_date(baseline.run.run_at),
            file=_link(link),
        ),
    ]


def _storm_row(storm: StormSummary | None, link: str | None) -> _Row:
    lost = None if storm is None else storm.lost
    if storm is None or lost is None or storm.run.reports < STORM_REPORTS_REQUIRED:
        return _Row(LOST)
    passed = storm.passed and lost == 0
    return _Row(
        measure=LOST,
        result=str(lost) if passed else STORM_FAILED,
        count=f"{lost}/{storm.run.reports}" if passed else EMPTY,
        reports=str(storm.run.reports),
        split="storm",
        date=_utc_date(storm.run.run_at),
        file=_link(link),
    )


def _table_line(cells: Sequence[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def render_results(
    baseline: EvalResults | None,
    storm: StormSummary | None,
    *,
    all_split: EvalResults | None = None,
    links: ResultLinks,
) -> str:
    """The text that goes between the markers, ending in a newline."""
    rows = _baseline_rows(baseline, links.baseline)
    urgent_all = _Row(URGENT_ALL)
    if all_split is not None:
        score = all_split.metrics.urgent_in_top.score
        urgent_all = _rate_row(URGENT_ALL, score, all_split, links.all_split)
    rows.insert(rows.index(next(r for r in rows if r.measure == URGENT)) + 1, urgent_all)
    rows.append(_storm_row(storm, links.storm))
    lines = [
        "Generated by `make evals-report` from `evals/results/`: the test-split "
        "`baseline.json`, the `all`-split run from the same commit, and the newest 500-report "
        f'storm replay. A row reads "{NOT_MEASURED}" until its file is committed, and CI fails '
        "if this table differs from the committed files. For the storm, Reports and Count use "
        "the run's planned report count, and a run that failed any check reads "
        f'"{STORM_FAILED}". The Target column is the scope\'s goal, not a result.',
        "",
        _table_line(HEADER),
        _table_line(["---"] * len(HEADER)),
        *(_table_line(row.cells()) for row in rows),
    ]
    return "\n".join(lines) + "\n"


def replace_between_markers(readme: str, body: str) -> str:
    """`readme` with only the text between the markers replaced by a newline and `body`."""
    starts, ends = readme.count(START_MARKER), readme.count(END_MARKER)
    start = readme.find(START_MARKER)
    end = readme.find(END_MARKER)
    if starts != 1 or ends != 1 or end < start:
        raise MarkerError(
            f"The README needs exactly one {START_MARKER} followed by exactly one {END_MARKER}; "
            f"it has {starts} start and {ends} end markers"
            + (", in the wrong order." if starts == ends == 1 else ".")
        )
    inner_start = start + len(START_MARKER)
    return f"{readme[:inner_start]}\n{body}{readme[end:]}"
