import importlib.util
from enum import StrEnum
from pathlib import Path
from typing import Any

import pytest

from app.domain.enums import (
    Actor,
    ClosedReason,
    DamageType,
    DescriptionSource,
    EventKind,
    ExtractionStatus,
    IncidentStatus,
    JobStatus,
    LlmCallOutcome,
    LocationSource,
    Severity,
    SourceType,
    WorkOrderStatus,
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


def _migration_0009() -> Any:
    versions = Path(__file__).resolve().parent.parent / "migrations" / "versions"
    path = versions / "0009_work_orders.py"
    spec = importlib.util.spec_from_file_location("migration_0009", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("enum_cls", "constant"),
    [
        (WorkOrderStatus, "WORK_ORDER_STATUSES"),
        (DescriptionSource, "DESCRIPTION_SOURCES"),
        (LlmCallOutcome, "LLM_CALL_OUTCOMES"),
    ],
    ids=lambda v: getattr(v, "__name__", str(v)),
)
def test_work_order_enums_match_the_migration_checks(
    enum_cls: type[StrEnum], constant: str
) -> None:
    assert [member.value for member in enum_cls] == list(getattr(_migration_0009(), constant))


def test_feature_8_error_codes_exist() -> None:
    from app.domain import error_codes

    for code in (
        "WORK_ORDER_NOT_FOUND",
        "WORK_ORDER_NOT_DRAFT",
        "WORK_ORDER_STALE",
        "WORK_ORDER_ALREADY_APPROVED",
    ):
        assert getattr(error_codes, code) == code
