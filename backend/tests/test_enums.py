from enum import StrEnum

import pytest

from app.domain.enums import (
    Actor,
    ClosedReason,
    DamageType,
    EventKind,
    ExtractionStatus,
    IncidentStatus,
    JobStatus,
    LocationSource,
    Severity,
    SourceType,
)

SPEC_VALUES: list[tuple[type[StrEnum], list[str]]] = [
    (SourceType, ["resident", "simulator", "eval"]),
    (LocationSource, ["gps", "exif", "manual", "landmark", "none"]),
    (DamageType, ["fallen_tree", "flooding", "road_damage", "downed_line"]),
    (Severity, ["low", "medium", "high"]),
    (ExtractionStatus, ["succeeded", "failed"]),
    (IncidentStatus, ["open", "merged", "closed"]),
    (
        EventKind,
        [
            "create",
            "merge",
            "split",
            "undo",
            "status_change",
            "work_order_drafted",
            "work_order_approved",
            "work_order_rejected",
        ],
    ),
    (Actor, ["system", "dispatcher"]),
    (JobStatus, ["pending", "processing", "done", "failed"]),
    (ClosedReason, ["resolved", "duplicate", "not_actionable", "invalid"]),
]


@pytest.mark.parametrize(
    ("enum_cls", "expected"), SPEC_VALUES, ids=lambda v: getattr(v, "__name__", "")
)
def test_enum_values_match_spec(enum_cls: type[StrEnum], expected: list[str]) -> None:
    assert [member.value for member in enum_cls] == expected


def test_members_behave_as_their_strings() -> None:
    assert DamageType("fallen_tree") is DamageType.FALLEN_TREE
    assert f"{JobStatus.PENDING}" == "pending"
    assert isinstance(JobStatus.PENDING, str)


def test_feature_7_error_codes_exist() -> None:
    from app.domain import error_codes

    assert error_codes.INVALID_STATUS_TRANSITION == "INVALID_STATUS_TRANSITION"
    assert error_codes.PHOTO_NOT_FOUND == "PHOTO_NOT_FOUND"
    assert error_codes.MERGE_CHAIN_INVALID == "MERGE_CHAIN_INVALID"
