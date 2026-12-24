"""Eval results files, the baseline comparison and the git state (Feature 9 task 13)."""

import re
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from app.evals.metrics import (
    ConfidenceBucket,
    ConfidenceTable,
    LocationError,
    MergeScores,
    Ratio,
    TypeAccuracy,
    UrgentInTop,
)
from app.evals.results import (
    EvalMetrics,
    EvalResults,
    GitStateError,
    RatioResult,
    RunInfo,
    Spread,
    Thresholds,
    compare,
    git_state,
    load,
    results_path,
    write,
)

SHA = "0123456789abcdef0123456789abcdef01234567"


def _metrics(**changes: object) -> EvalMetrics:
    metrics = EvalMetrics.build(
        merge=MergeScores(precision=Ratio(46, 50), recall=Ratio(40, 50)),
        types=TypeAccuracy(
            accuracy=Ratio(85, 100),
            no_damage=Ratio(3, 4),
            confusion={"fallen_tree": {"fallen_tree": 20, "no_extraction": 1}},
            macro_f1=0.84,
        ),
        urgent=UrgentInTop(score=Ratio(5, 6), hits=5, k=10, ranked=()),
        urgent_capped=UrgentInTop(score=Ratio(6, 6), hits=6, k=10, ranked=()),
        single_report_cap=60,
        location=LocationError(median_m=40.0, p90_m=80.0, n=12),
        extraction_failures=Ratio(2, 100),
        recorded_model_failures=2,
        unexpected_failures=0,
        confidence=ConfidenceTable(
            below=Ratio(4, 98),
            buckets=(ConfidenceBucket(low=0.0, high=0.4, accuracy=Ratio(1, 4)),),
        ),
        cap_hits=0,
    )
    return metrics.model_copy(update=changes)


def _results(*, split: str = "test", dirty: bool = False, **metric_changes: object) -> EvalResults:
    return EvalResults(
        run=RunInfo(
            git_sha=SHA,
            dirty=dirty,
            dataset_version="d" * 64,
            split=split,
            replay_model="gemini-2.5-flash",
            prompt_version="v1",
            embedding_model="gemini-embedding-001",
            thresholds=Thresholds(
                merge_max_distance_m=150,
                merge_min_similarity=0.75,
                merge_time_window_h=12,
                extraction_min_confidence=0.4,
            ),
            rules_sha256="r" * 64,
            cache_sha256="c" * 64,
            received_base=datetime(2026, 1, 15, 8, 0, tzinfo=UTC),
            order_seeds=[],
            run_at=datetime(2026, 12, 24, 10, 30, tzinfo=UTC),
            duration_s=12.5,
        ),
        metrics=_metrics(**metric_changes),
    )


def test_every_rate_has_numerator_denominator_and_value() -> None:
    metrics = _metrics()

    assert metrics.merge_precision == RatioResult(num=46, den=50, value=0.92)
    assert metrics.urgent_in_top.score == RatioResult(num=5, den=6, value=5 / 6)
    assert RatioResult.of(Ratio(0, 0)).value is None


def test_json_round_trip(tmp_path: Path) -> None:
    results = _results()
    results = results.model_copy(
        update={"orders": {"merge_precision": Spread(mean=0.9, min=0.88, max=0.92)}}
    )

    json_path, md_path = write(results, tmp_path)

    assert load(json_path) == results
    assert md_path.is_file()


def test_file_names_match_the_spec(tmp_path: Path) -> None:
    path = results_path(tmp_path, date(2026, 12, 24), SHA, "test")

    assert path == tmp_path / "2026-12-24-0123456-test-replay.json"

    json_path, md_path = write(_results(), tmp_path)
    assert json_path.name == "2026-12-24-0123456-test-replay.json"
    assert md_path.name == "2026-12-24-0123456-test-replay.md"


def test_three_point_precision_drop_is_a_regression() -> None:
    baseline = _results()
    current = _results(merge_precision=RatioResult.of(Ratio(89, 100)))

    regressions = compare(baseline, current)

    assert [r.metric for r in regressions] == ["merge_precision"]
    assert "0.920" in regressions[0].message
    assert "0.890" in regressions[0].message


def test_exactly_two_points_is_not_a_regression() -> None:
    baseline = _results()
    current = _results(merge_precision=RatioResult.of(Ratio(90, 100)))

    assert compare(baseline, current, tolerance_pts=2.0) == []


def test_rates_that_rise_are_not_regressions() -> None:
    current = _results(type_accuracy=RatioResult.of(Ratio(99, 100)))

    assert compare(_results(), current) == []


def test_unexpected_failures_and_cap_hits_are_always_regressions() -> None:
    baseline = _results(unexpected_failures=1, cap_hits=3)
    current = _results(unexpected_failures=1, cap_hits=3)

    assert {r.metric for r in compare(baseline, current)} == {"unexpected_failures", "cap_hits"}


def test_location_error_allows_ten_percent_of_the_baseline_median() -> None:
    def located(median: float) -> EvalResults:
        return _results(location_error=LocationError(median_m=median, p90_m=90.0, n=12))

    assert compare(located(40.0), located(44.0)) == []
    assert [r.metric for r in compare(located(40.0), located(44.1))] == ["location_median_m"]


def test_a_metric_that_can_no_longer_be_measured_is_a_regression() -> None:
    current = _results(merge_precision=RatioResult.of(Ratio(0, 0)))

    assert [r.metric for r in compare(_results(), current)] == ["merge_precision"]


def test_compare_refuses_different_splits() -> None:
    with pytest.raises(ValueError, match="split"):
        compare(_results(split="test"), _results(split="dev"))


def test_markdown_shows_targets_as_goals_never_pass_or_fail(tmp_path: Path) -> None:
    _, md_path = write(_results(), tmp_path)
    text = md_path.read_text()

    assert "target ≥ 0.90" in text
    assert "0.920 (46/50)" in text
    assert "5 of 10" in text
    assert not re.search(r"\b(pass|passed|fail|failed)\b", text, re.IGNORECASE)


def test_markdown_flags_a_dirty_tree(tmp_path: Path) -> None:
    _, clean_md = write(_results(), tmp_path / "clean")
    _, dirty_md = write(_results(dirty=True), tmp_path / "dirty")

    assert "uncommitted" not in clean_md.read_text()
    assert "uncommitted" in dirty_md.read_text()


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def test_git_state_reads_the_sha_and_flags_a_dirty_tree(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    (tmp_path / "a.txt").write_text("one")
    _git(tmp_path, "add", "a.txt")
    _git(tmp_path, "commit", "-q", "-m", "first")

    clean = git_state(tmp_path)
    assert re.fullmatch(r"[0-9a-f]{40}", clean.sha)
    assert clean.short_sha == clean.sha[:7]
    assert clean.dirty is False

    (tmp_path / "a.txt").write_text("two")
    assert git_state(tmp_path).dirty is True


def test_git_state_outside_a_repository_raises(tmp_path: Path) -> None:
    with pytest.raises(GitStateError):
        git_state(tmp_path)
