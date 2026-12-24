"""Merge domain types (Feature 5): thresholds, reasons, failed checks and result types."""

import json
import uuid

from app.config import Settings
from app.domain.merge import (
    FAILED_CHECK_ORDER,
    CreateReason,
    FailedCheck,
    MergeThresholds,
    SplitResult,
    UndoResult,
)
from app.managers.placement_protocols import MergeManager


def test_thresholds_come_from_settings() -> None:
    settings = Settings(
        _env_file=None,
        merge_max_distance_m=200,
        merge_time_window_h=6,
        merge_min_similarity=0.8,
        merge_allow_incident_merge=False,
        merge_min_radius_m=15,
        merge_max_candidates=50,
        extraction_min_confidence=0.5,
    )

    thresholds = MergeThresholds.from_settings(settings)

    assert thresholds == MergeThresholds(
        max_distance_m=200,
        time_window_h=6,
        min_similarity=0.8,
        min_confidence=0.5,
        allow_incident_merge=False,
        min_radius_m=15,
        max_candidates=50,
    )


def test_evidence_has_exactly_the_five_threshold_keys_as_plain_json() -> None:
    evidence = MergeThresholds.from_settings(Settings(_env_file=None)).as_evidence()

    assert evidence == {
        "max_distance_m": 150.0,
        "time_window_h": 12.0,
        "min_similarity": 0.75,
        "min_confidence": 0.4,
        "allow_incident_merge": True,
    }
    assert json.loads(json.dumps(evidence)) == evidence


def test_time_window_in_seconds() -> None:
    thresholds = MergeThresholds.from_settings(Settings(_env_file=None, merge_time_window_h=2))

    assert thresholds.time_window_s == 7200


def test_failed_checks_are_in_the_documented_order() -> None:
    assert FAILED_CHECK_ORDER == (
        FailedCheck.DAMAGE_TYPE,
        FailedCheck.DISTANCE,
        FailedCheck.TIME_WINDOW,
        FailedCheck.EMBEDDING_MODEL,
        FailedCheck.SIMILARITY,
        FailedCheck.BLOCKED,
    )
    assert [check.value for check in FAILED_CHECK_ORDER] == [
        "damage_type",
        "distance",
        "time_window",
        "embedding_model",
        "similarity",
        "blocked",
    ]


def test_create_reasons() -> None:
    assert {reason.value for reason in CreateReason} == {
        "no_candidate",
        "no_location",
        "low_confidence",
        "unclassified",
        "no_embedding",
        "split",
        "undo",
    }


def test_result_types_hold_what_feature_7_reads() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    split = SplitResult(source_incident_id=a, created_incident_id=b, merge_blocks_created=2)
    undo = UndoResult(
        source_incident_id=a,
        target_incident_id=b,
        restored=True,
        report_ids_moved=(uuid.uuid4(),),
        report_ids_skipped=(),
        merge_blocks_created=1,
    )

    assert split.merge_blocks_created == 2
    assert undo.restored is True


def test_the_protocol_has_place_split_and_undo() -> None:
    for name in ("place", "split", "undo"):
        assert callable(getattr(MergeManager, name))
