"""What the extraction worker reads from and writes to `reports` and `report_extractions`."""

import uuid
from dataclasses import dataclass
from typing import Any

from app.extraction.schema import ExtractionOutput


@dataclass(frozen=True, slots=True)
class StoredReport:
    report_id: uuid.UUID
    text: str | None
    photo_key: str | None
    audio_key: str | None
    content_hash: str
    deleted: bool


@dataclass(frozen=True, slots=True)
class StoredExtraction:
    """A succeeded extraction. `root_id` is the row that holds the original model answer:
    this row, or the one it was copied from."""

    id: uuid.UUID
    root_id: uuid.UUID
    report_id: uuid.UUID
    model: str
    prompt_version: str
    output: ExtractionOutput
    embedding: list[float]
    embedding_model: str
    latency_ms: int | None


@dataclass(frozen=True, slots=True)
class NewSucceededExtraction:
    report_id: uuid.UUID
    model: str
    prompt_version: str
    output: ExtractionOutput
    embedding: list[float]
    embedding_model: str
    latency_ms: int | None
    gemini_calls: int
    source_extraction_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class NewFailedExtraction:
    report_id: uuid.UUID
    model: str
    prompt_version: str
    error: str
    latency_ms: int
    gemini_calls: int
    raw_output: dict[str, Any] | None = None


# `model` for a failed attempt that never reached a model (unreadable photo, replay miss).
NO_MODEL = "none"
