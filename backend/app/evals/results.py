"""Eval results: the `EvalResults` file model, the `.json` and `.md` files, the baseline
comparison and the git state. No database.

Every rate is stored as `{num, den, value}`, so a result can be re-checked by hand. The `.md`
shows the spec's targets next to each result as goals, never as pass or fail.
"""

import math
import subprocess
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Final, Self

from pydantic import BaseModel, ConfigDict

from app.evals.metrics import (
    ConfidenceTable,
    LocationError,
    MergeScores,
    Ratio,
    TypeAccuracy,
    UrgentInTop,
)

RESULTS_MODE: Final = "replay"  # `evals run` has no live mode (only `record` calls a model)
SHORT_SHA_LENGTH: Final = 7
# Rates may drop this many percentage points before `compare` calls it a regression (spec).
DEFAULT_TOLERANCE_PTS: Final = 2.0
# The median location error may grow by this share of the baseline (plan decision).
DEFAULT_LOCATION_TOLERANCE: Final = 0.10
# Float noise: 0.92 - 0.90 is 2.0000000000000018 points, which must not count as a drop.
_POINTS_DECIMALS: Final = 9
_PERCENT: Final = 100

_MODEL = ConfigDict(extra="forbid", frozen=True)


class RatioResult(BaseModel):
    model_config = _MODEL

    num: int
    den: int
    value: float | None

    @classmethod
    def of(cls, ratio: Ratio) -> Self:
        return cls(num=ratio.num, den=ratio.den, value=ratio.value)


class UrgentResult(BaseModel):
    model_config = _MODEL

    score: RatioResult  # hits / min(k, urgent true incidents, open incidents)
    hits: int
    k: int

    @classmethod
    def of(cls, urgent: UrgentInTop) -> Self:
        return cls(score=RatioResult.of(urgent.score), hits=urgent.hits, k=urgent.k)


class LocationResult(BaseModel):
    model_config = _MODEL

    median_m: float | None
    p90_m: float | None
    n: int

    @classmethod
    def of(cls, location: LocationError) -> Self:
        return cls(median_m=location.median_m, p90_m=location.p90_m, n=location.n)


class BucketResult(BaseModel):
    model_config = _MODEL

    low: float
    high: float
    accuracy: RatioResult


class Thresholds(BaseModel):
    model_config = _MODEL

    merge_max_distance_m: float
    merge_min_similarity: float
    merge_time_window_h: float
    extraction_min_confidence: float


class RunInfo(BaseModel):
    model_config = _MODEL

    git_sha: str
    dirty: bool  # a run from a tree with changes can't become the baseline
    dataset_version: str
    split: str  # dev | test | all
    mode: str = RESULTS_MODE
    replay_model: str
    prompt_version: str
    embedding_model: str
    thresholds: Thresholds
    rules_sha256: str
    cache_sha256: str
    received_base: datetime
    order_seeds: list[int]
    run_at: datetime
    duration_s: float


class EvalMetrics(BaseModel):
    model_config = _MODEL

    merge_precision: RatioResult
    merge_recall: RatioResult
    type_accuracy: RatioResult
    no_damage_unclassified: RatioResult
    confusion: dict[str, dict[str, int]]
    macro_f1: float | None
    urgent_in_top: UrgentResult
    urgent_in_top_capped: UrgentResult  # D11: the same, with the single-report cap
    single_report_cap: int
    location_error: LocationResult
    extraction_failures: RatioResult
    recorded_model_failures: int
    unexpected_failures: int  # must be 0
    below_confidence: RatioResult
    confidence_buckets: list[BucketResult]
    cap_hits: int  # `hit MERGE_MAX_CANDIDATES` warnings; must be 0

    @classmethod
    def build(
        cls,
        *,
        merge: MergeScores,
        types: TypeAccuracy,
        urgent: UrgentInTop,
        urgent_capped: UrgentInTop,
        single_report_cap: int,
        location: LocationError,
        extraction_failures: Ratio,
        recorded_model_failures: int,
        unexpected_failures: int,
        confidence: ConfidenceTable,
        cap_hits: int,
    ) -> Self:
        """From the pure metric types (`app.evals.metrics`)."""
        return cls(
            merge_precision=RatioResult.of(merge.precision),
            merge_recall=RatioResult.of(merge.recall),
            type_accuracy=RatioResult.of(types.accuracy),
            no_damage_unclassified=RatioResult.of(types.no_damage),
            confusion=types.confusion,
            macro_f1=types.macro_f1,
            urgent_in_top=UrgentResult.of(urgent),
            urgent_in_top_capped=UrgentResult.of(urgent_capped),
            single_report_cap=single_report_cap,
            location_error=LocationResult.of(location),
            extraction_failures=RatioResult.of(extraction_failures),
            recorded_model_failures=recorded_model_failures,
            unexpected_failures=unexpected_failures,
            below_confidence=RatioResult.of(confidence.below),
            confidence_buckets=[
                BucketResult(low=b.low, high=b.high, accuracy=RatioResult.of(b.accuracy))
                for b in confidence.buckets
            ],
            cap_hits=cap_hits,
        )


class Spread(BaseModel):
    """One metric over `--orders N` shuffled submission orders."""

    model_config = _MODEL

    mean: float | None
    min: float | None
    max: float | None


class EvalResults(BaseModel):
    model_config = _MODEL

    run: RunInfo
    metrics: EvalMetrics  # always the fixed submission order
    orders: dict[str, Spread] | None = None


def results_path(
    results_dir: Path, run_date: date, git_sha: str, split: str, mode: str = RESULTS_MODE
) -> Path:
    """`<results_dir>/<YYYY-MM-DD>-<sha7>-<split>-<mode>.json`; the `.md` shares the stem."""
    return results_dir / f"{run_date.isoformat()}-{git_sha[:SHORT_SHA_LENGTH]}-{split}-{mode}.json"


def load(path: Path) -> EvalResults:
    return EvalResults.model_validate_json(path.read_text(encoding="utf-8"))


def write(results: EvalResults, results_dir: Path) -> tuple[Path, Path]:
    run = results.run
    json_path = results_path(
        results_dir, run.run_at.astimezone(UTC).date(), run.git_sha, run.split, run.mode
    )
    md_path = json_path.with_suffix(".md")
    results_dir.mkdir(parents=True, exist_ok=True)
    json_path.write_text(results.model_dump_json(indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(results), encoding="utf-8")
    return json_path, md_path


# --- the baseline comparison ---


@dataclass(frozen=True, slots=True)
class Regression:
    metric: str
    baseline: float | None
    current: float | None
    message: str


# Rates where higher is better; each may drop by `tolerance_pts`.
_COMPARED_RATES: Final = ("merge_precision", "merge_recall", "type_accuracy")


def _compared_rates(metrics: EvalMetrics) -> dict[str, float | None]:
    rates = {name: getattr(metrics, name).value for name in _COMPARED_RATES}
    rates["urgent_in_top"] = metrics.urgent_in_top.score.value
    return rates


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def compare(
    baseline: EvalResults,
    current: EvalResults,
    *,
    tolerance_pts: float = DEFAULT_TOLERANCE_PTS,
    location_tolerance: float = DEFAULT_LOCATION_TOLERANCE,
) -> list[Regression]:
    """What got worse than the baseline. A drop of exactly `tolerance_pts` is allowed."""
    if baseline.run.split != current.run.split:
        raise ValueError(
            f"Can't compare a {current.run.split!r} run with a {baseline.run.split!r} "
            "baseline: the split differs."
        )
    regressions: list[Regression] = []
    base_rates = _compared_rates(baseline.metrics)
    for name, now in _compared_rates(current.metrics).items():
        before = base_rates[name]
        if before is None:
            continue
        if now is None:
            regressions.append(
                Regression(name, before, now, f"{name} was {_fmt(before)} and is now n/a")
            )
            continue
        drop = round((before - now) * _PERCENT, _POINTS_DECIMALS)
        if drop > tolerance_pts:
            regressions.append(
                Regression(
                    name,
                    before,
                    now,
                    f"{name} fell from {_fmt(before)} to {_fmt(now)} ({drop:.1f} points; "
                    f"{tolerance_pts:.1f} allowed)",
                )
            )

    before_m = baseline.metrics.location_error.median_m
    now_m = current.metrics.location_error.median_m
    if before_m is not None:
        allowed = before_m * (1 + location_tolerance)
        if now_m is None or now_m > allowed:
            regressions.append(
                Regression(
                    "location_median_m",
                    before_m,
                    now_m,
                    f"median location error went from {before_m:.1f} m to "
                    f"{'n/a' if now_m is None else f'{now_m:.1f} m'} (at most {allowed:.1f} m "
                    "allowed)",
                )
            )

    for name in ("unexpected_failures", "cap_hits"):
        count = getattr(current.metrics, name)
        if count > 0:
            regressions.append(
                Regression(name, None, float(count), f"{name} is {count}; it must be 0")
            )
    return regressions


# --- git ---


class GitStateError(RuntimeError):
    """The working directory isn't a git checkout, or git isn't installed."""


@dataclass(frozen=True, slots=True)
class GitState:
    sha: str
    dirty: bool

    @property
    def short_sha(self) -> str:
        return self.sha[:SHORT_SHA_LENGTH]


def _git(repo_dir: Path, *args: str) -> str:
    try:
        done = subprocess.run(
            ["git", *args], cwd=repo_dir, check=True, capture_output=True, text=True
        )
    except (OSError, subprocess.CalledProcessError) as err:
        raise GitStateError(f"Can't read the git state of {repo_dir}: {err}") from err
    return done.stdout.strip()


def git_state(repo_dir: Path) -> GitState:
    """HEAD's SHA, and whether tracked files have changes. Untracked files don't count, so
    earlier, uncommitted results files don't mark every later run dirty."""
    sha = _git(repo_dir, "rev-parse", "HEAD")
    changes = _git(repo_dir, "status", "--porcelain", "--untracked-files=no")
    return GitState(sha=sha, dirty=bool(changes))


# --- the .md summary ---

# The spec's targets: goals to read the numbers against, not pass marks.
TARGETS: Final = {
    "merge_precision": "target ≥ 0.90",
    "merge_recall": "target ≥ 0.80",
    "type_accuracy": "target ≥ 0.85",
    "urgent_in_top": "target 9 of 10",
    "location_median_m": "target < 50 m",
    "unexpected_failures": "must be 0",
    "cap_hits": "must be 0",
}


def _ratio(ratio: RatioResult) -> str:
    return f"{_fmt(ratio.value)} ({ratio.num}/{ratio.den})"


def _urgent(urgent: UrgentResult) -> str:
    return f"{_ratio(urgent.score)}; {urgent.hits} of {urgent.k}"


def _metres(value: float | None) -> str:
    return "n/a" if value is None or math.isnan(value) else f"{value:.1f} m"


def render_markdown(results: EvalResults) -> str:
    run, m = results.run, results.metrics
    t = run.thresholds
    lines = [f"# Eval results: {run.split} split, {run.mode}", ""]
    if run.dirty:
        lines += [
            "> The working tree had uncommitted changes, so this run can't become the baseline.",
            "",
        ]
    lines += [
        "| Metric | Result | Goal |",
        "|---|---|---|",
        f"| Merge precision (pairwise) | {_ratio(m.merge_precision)} | "
        f"{TARGETS['merge_precision']} |",
        f"| Merge recall (pairwise) | {_ratio(m.merge_recall)} | {TARGETS['merge_recall']} |",
        f"| Damage type accuracy | {_ratio(m.type_accuracy)} | {TARGETS['type_accuracy']} |",
        f"| Macro-F1 (four types) | {_fmt(m.macro_f1)} | |",
        f'| "No damage" reports left unclassified | {_ratio(m.no_damage_unclassified)} | |',
        f"| Urgent in the top {m.urgent_in_top.k} | {_urgent(m.urgent_in_top)} | "
        f"{TARGETS['urgent_in_top']} |",
        f"| Same, single-report cap {m.single_report_cap} (D11) | "
        f"{_urgent(m.urgent_in_top_capped)} | |",
        f"| Location error, GPS (median) | {_metres(m.location_error.median_m)} "
        f"(n = {m.location_error.n}) | {TARGETS['location_median_m']} |",
        f"| Location error, GPS (p90) | {_metres(m.location_error.p90_m)} | |",
        f"| Reports with no extraction | {_ratio(m.extraction_failures)} | |",
        f"| Recorded model failures | {m.recorded_model_failures} | |",
        f"| Unexpected failures | {m.unexpected_failures} | {TARGETS['unexpected_failures']} |",
        f"| Below EXTRACTION_MIN_CONFIDENCE | {_ratio(m.below_confidence)} | |",
        f"| Candidate cap hits | {m.cap_hits} | {TARGETS['cap_hits']} |",
        "",
        "## Accuracy by confidence",
        "",
        "| Confidence | Accuracy |",
        "|---|---|",
    ]
    lines += [
        f"| {b.low:.1f} to {b.high:.1f} | {_ratio(b.accuracy)} |" for b in m.confidence_buckets
    ]
    columns = list(next(iter(m.confusion.values()), {}))
    lines += [
        "",
        "## Confusion matrix (rows: label; columns: extraction)",
        "",
        "| | " + " | ".join(columns) + " |",
        "|---|" + "---|" * len(columns),
    ]
    lines += [
        f"| {row} | " + " | ".join(str(cells.get(c, 0)) for c in columns) + " |"
        for row, cells in m.confusion.items()
    ]
    if results.orders:
        lines += ["", f"## Over {len(run.order_seeds)} shuffled orders", ""]
        lines += ["| Metric | Mean | Min | Max |", "|---|---|---|---|"]
        lines += [
            f"| {name} | {_fmt(s.mean)} | {_fmt(s.min)} | {_fmt(s.max)} |"
            for name, s in results.orders.items()
        ]
    lines += [
        "",
        "## Run",
        "",
        f"- git {run.git_sha[:SHORT_SHA_LENGTH]}{' (uncommitted changes)' if run.dirty else ''}",
        f"- dataset_version {run.dataset_version}",
        f"- model {run.replay_model}, prompt {run.prompt_version}, "
        f"embeddings {run.embedding_model}",
        f"- merge: {t.merge_max_distance_m:g} m, similarity {t.merge_min_similarity:g}, "
        f"{t.merge_time_window_h:g} h; EXTRACTION_MIN_CONFIDENCE {t.extraction_min_confidence:g}",
        f"- rules.yaml sha256 {run.rules_sha256}",
        f"- cache sha256 {run.cache_sha256}",
        f"- received times from {run.received_base.isoformat()}",
        f"- run at {run.run_at.isoformat()} in {run.duration_s:.1f} s",
    ]
    return "\n".join(lines) + "\n"
