"""What the live stream reads from `incident_events` (Feature 4)."""

import uuid
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class IncidentEventRef:
    incident_id: uuid.UUID
    created_at: datetime
    id: uuid.UUID
