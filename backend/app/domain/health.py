from dataclasses import dataclass, field
from enum import StrEnum

COMPONENT_OK = "ok"
COMPONENT_UNREACHABLE = "unreachable"
EXTENSION_MISSING = "missing"
# Reported for every extension when the database can't be reached to ask.
EXTENSION_UNKNOWN = "unknown"


class HealthStatus(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"


@dataclass(frozen=True)
class HealthReport:
    status: HealthStatus
    database: str
    extensions: dict[str, str] = field(default_factory=dict)
    queue: dict[str, int] = field(default_factory=dict)
