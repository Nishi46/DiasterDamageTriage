from enum import StrEnum

import pytest

from app.domain.enums import (
    EmbeddingProvider,
    ExtractionErrorCode,
    ExtractionMode,
    ExtractionPauseReason,
    WaterDepth,
)

EXTRACTION_VALUES: list[tuple[type[StrEnum], list[str]]] = [
    (ExtractionMode, ["live", "replay"]),
    (EmbeddingProvider, ["gemini", "ollama"]),
    (WaterDepth, ["none", "shallow", "deep"]),
    (ExtractionPauseReason, ["daily_budget", "rate_limit"]),
    (
        ExtractionErrorCode,
        [
            "INVALID_PAYLOAD",
            "REPORT_NOT_FOUND",
            "PHOTO_UNREADABLE",
            "REPLAY_CACHE_MISS",
            "NO_MODEL_AVAILABLE",
            "MODEL_REQUEST_REJECTED",
            "MODEL_AUTH_REJECTED",
            "SAFETY_BLOCKED",
            "INVALID_OUTPUT",
            "EMBEDDING_FAILED",
            "EMBEDDING_DIMENSION_MISMATCH",
            "DEFERRED",
        ],
    ),
]


@pytest.mark.parametrize(
    ("enum_cls", "expected"), EXTRACTION_VALUES, ids=lambda v: getattr(v, "__name__", "")
)
def test_extraction_enum_values(enum_cls: type[StrEnum], expected: list[str]) -> None:
    assert [member.value for member in enum_cls] == expected
