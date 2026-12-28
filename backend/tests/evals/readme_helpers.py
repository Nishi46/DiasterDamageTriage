"""Results files for the README generator's tests (Feature 11 tasks 4.1 and 4.2).

`storm_results` builds the storm runner's own `StormResults`, so the README's small
`StormSummary` is always tested against the real file format.
"""

from datetime import UTC, datetime

from app.evals.metrics import (
    ConfidenceBucket,
    ConfidenceTable,
    LocationError,
    MergeScores,
    Ratio,
    TypeAccuracy,
    UrgentInTop,
)
from app.evals.results import EvalMetrics, EvalResults, RunInfo, Thresholds
from app.storm.checks import CheckName
from app.storm.runner import (
    CheckOut,
    LatencyOut,
    QueueDepthOut,
    RatioOut,
    StormResults,
    StormRunInfo,
    StormStats,
    SyntheticMergeOut,
)

SHA = "0123456789abcdef0123456789abcdef01234567"
OTHER_SHA = "fedcba9876543210fedcba9876543210fedcba98"
RUN_AT = datetime(2026, 12, 24, 10, 30, tzinfo=UTC)
PRECISION = Ratio(46, 50)
RECALL = Ratio(40, 50)
ACCURACY = Ratio(85, 100)
URGENT = Ratio(5, 6)
LOCATION = LocationError(median_m=40.0, p90_m=80.0, n=12)


def eval_results(
    *,
    split: str = "test",
    git_sha: str = SHA,
    run_at: datetime = RUN_AT,
    precision: Ratio = PRECISION,
    recall: Ratio = RECALL,
    accuracy: Ratio = ACCURACY,
    urgent: Ratio = URGENT,
    location: LocationError = LOCATION,
    reports: int = 100,
) -> EvalResults:
    metrics = EvalMetrics.build(
        merge=MergeScores(precision=precision, recall=recall),
        types=TypeAccuracy(
            accuracy=accuracy,
            no_damage=Ratio(3, 4),
            confusion={"fallen_tree": {"fallen_tree": 20}},
            macro_f1=0.84,
        ),
        urgent=UrgentInTop(score=urgent, hits=urgent.num, k=10, ranked=()),
        urgent_capped=UrgentInTop(score=urgent, hits=urgent.num, k=10, ranked=()),
        single_report_cap=60,
        location=location,
        extraction_failures=Ratio(2, reports),
        recorded_model_failures=2,
        unexpected_failures=0,
        confidence=ConfidenceTable(
            below=Ratio(4, 98),
            buckets=(ConfidenceBucket(low=0.0, high=0.4, accuracy=Ratio(1, 4)),),
        ),
        cap_hits=0,
    )
    return EvalResults(
        run=RunInfo(
            git_sha=git_sha,
            dirty=False,
            dataset_version="d" * 64,
            split=split,
            replay_model="gemini-3.5-flash-lite",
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
            run_at=run_at,
            duration_s=12.5,
        ),
        metrics=metrics,
    )


def storm_results(
    *,
    reports: int = 500,
    lost: int = 0,
    passed: bool | None = None,
    run_at: datetime = RUN_AT,
    git_sha: str = SHA,
) -> StormResults:
    """`passed` defaults to whether nothing was lost; pass it to fail a run for another reason."""
    lost_details = [f"sub-{i} (report r-{i}): 0 done jobs [], 0 active links" for i in range(lost)]
    checks = [
        CheckOut(name=name.value, passed=True, details=[])
        for name in CheckName
        if name is not CheckName.ZERO_LOST
    ]
    checks.insert(
        1, CheckOut(name=CheckName.ZERO_LOST.value, passed=not lost_details, details=lost_details)
    )
    return StormResults(
        run=StormRunInfo(
            run_id="storm-1",
            git_sha=git_sha,
            dirty=False,
            dataset_version="d" * 64,
            replay_model="gemini-3.5-flash-lite",
            prompt_version="v1",
            embedding_model="gemini-embedding-001",
            seed=7,
            reports=reports,
            incidents=reports * 37 // 100,
            pool_items=90,
            duration_s=600,
            speed=50,
            concurrency=8,
            workers=2,
            time_scale=1,
            resubmit_rate=0.05,
            queue_lease_s=10,
            received_start=datetime(2026, 1, 15, 8, 0, tzinfo=UTC),
            run_at=run_at,
            elapsed_s=30.0,
        ),
        passed=not lost_details if passed is None else passed,
        exit_code=0 if not lost_details else 1,
        checks=checks,
        cache_miss_hashes=[],
        chaos=None,
        stats=StormStats(
            accepted=reports,
            stored=reports,
            resubmits_sent=25,
            connection_retries=0,
            status_counts={"201": reports},
            submit_s=12.0,
            reports_per_minute=2500.0,
            latency=LatencyOut(samples=reports, median_s=1.2, p95_s=3.4),
            queue_depth=QueueDepthOut(samples=30, max=40),
            drain_timed_out=False,
            synthetic_merge=SyntheticMergeOut(
                label="storm (synthetic)",
                precision=RatioOut(num=1, den=1, value=1.0),
                recall=RatioOut(num=1, den=1, value=1.0),
            ),
        ),
    )
