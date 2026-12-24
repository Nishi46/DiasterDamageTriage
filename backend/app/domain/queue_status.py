"""Queue counts and the extraction pause, as the dispatcher's header and banner show them.

`reason` is a code the client maps to copy (contracts R7). The banner shows only for
`daily_budget`; a per-minute `rate_limit` pause clears within a minute, and showing it
would make the banner flicker through a storm.
"""

from dataclasses import dataclass
from datetime import datetime

from app.domain.enums import ExtractionPauseReason


@dataclass(frozen=True, slots=True)
class QueueStatus:
    pending: int
    processing: int
    done: int
    failed: int
    extraction_paused: bool
    reason: ExtractionPauseReason | None
    resumes_at: datetime | None  # UTC
