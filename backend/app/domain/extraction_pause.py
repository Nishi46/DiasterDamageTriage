"""Whether extraction is paused, why, and until when (contracts R7)."""

from dataclasses import dataclass
from datetime import datetime

from app.domain.enums import ExtractionPauseReason


@dataclass(frozen=True, slots=True)
class ExtractionPause:
    paused: bool
    reason: ExtractionPauseReason | None = None
    resumes_at: datetime | None = None  # UTC


NOT_PAUSED = ExtractionPause(paused=False)
