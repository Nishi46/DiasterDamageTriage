"""Allowed values for the status and type columns, and the extraction worker's settings
and error codes.

The column enums (SourceType, LocationSource, DamageType, Severity, ExtractionStatus,
IncidentStatus, ClosedReason, EventKind, Actor, JobStatus, WorkOrderStatus, DescriptionSource,
LlmCallOutcome) are each mirrored by a CHECK
constraint in the migrations: changing one means writing a migration for the other. The
rest (ExtractionMode, EmbeddingProvider, WaterDepth, ExtractionPauseReason,
ExtractionErrorCode) live in settings, JSON or text columns with no CHECK, so they change in
code alone.
"""

from enum import StrEnum


class SourceType(StrEnum):
    RESIDENT = "resident"
    SIMULATOR = "simulator"
    EVAL = "eval"


class LocationSource(StrEnum):
    GPS = "gps"
    EXIF = "exif"
    MANUAL = "manual"
    LANDMARK = "landmark"
    NONE = "none"


class DamageType(StrEnum):
    FALLEN_TREE = "fallen_tree"
    FLOODING = "flooding"
    ROAD_DAMAGE = "road_damage"
    DOWNED_LINE = "downed_line"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ExtractionStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class IncidentStatus(StrEnum):
    OPEN = "open"
    MERGED = "merged"
    CLOSED = "closed"


class ClosedReason(StrEnum):
    """`incidents.closed_reason`, set exactly when the incident is closed (migration 0008)."""

    RESOLVED = "resolved"
    DUPLICATE = "duplicate"
    NOT_ACTIONABLE = "not_actionable"
    INVALID = "invalid"


class EventKind(StrEnum):
    CREATE = "create"
    MERGE = "merge"
    SPLIT = "split"
    UNDO = "undo"
    STATUS_CHANGE = "status_change"
    WORK_ORDER_DRAFTED = "work_order_drafted"
    WORK_ORDER_APPROVED = "work_order_approved"
    WORK_ORDER_REJECTED = "work_order_rejected"


class Actor(StrEnum):
    SYSTEM = "system"
    DISPATCHER = "dispatcher"


class JobStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


class WorkOrderStatus(StrEnum):
    """`work_orders.status` (migration 0009, Feature 8)."""

    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"


class DescriptionSource(StrEnum):
    """Who wrote `work_orders.description`: Gemini, or the fixed template."""

    LLM = "llm"
    TEMPLATE = "template"


class LlmCallOutcome(StrEnum):
    """`work_order_llm_calls.outcome`: how one Gemini call for a description ended."""

    SUCCEEDED = "succeeded"
    MODEL_ERROR = "model_error"
    INVALID_OUTPUT = "invalid_output"


class ExtractionMode(StrEnum):
    LIVE = "live"
    REPLAY = "replay"


class EmbeddingProvider(StrEnum):
    GEMINI = "gemini"
    OLLAMA = "ollama"


class WaterDepth(StrEnum):
    NONE = "none"
    SHALLOW = "shallow"
    DEEP = "deep"


class ExtractionPauseReason(StrEnum):
    DAILY_BUDGET = "daily_budget"
    RATE_LIMIT = "rate_limit"


class ExtractionErrorCode(StrEnum):
    """Prefix of `queue_jobs.last_error` and `report_extractions.error` for a failed attempt.

    DEFERRED only prefixes a failed row: the one a deferred run writes to record the Gemini
    calls it already made. The job itself is postponed, not failed.
    """

    INVALID_PAYLOAD = "INVALID_PAYLOAD"
    REPORT_NOT_FOUND = "REPORT_NOT_FOUND"
    PHOTO_UNREADABLE = "PHOTO_UNREADABLE"
    REPLAY_CACHE_MISS = "REPLAY_CACHE_MISS"
    NO_MODEL_AVAILABLE = "NO_MODEL_AVAILABLE"
    MODEL_REQUEST_REJECTED = "MODEL_REQUEST_REJECTED"
    MODEL_AUTH_REJECTED = "MODEL_AUTH_REJECTED"
    SAFETY_BLOCKED = "SAFETY_BLOCKED"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    EMBEDDING_FAILED = "EMBEDDING_FAILED"
    EMBEDDING_DIMENSION_MISMATCH = "EMBEDDING_DIMENSION_MISMATCH"
    DEFERRED = "DEFERRED"
