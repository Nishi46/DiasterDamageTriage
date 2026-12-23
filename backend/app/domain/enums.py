"""Allowed values for every status and type column.

Each enum is mirrored by a CHECK constraint in the migrations. Changing one
means writing a migration for the other.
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
