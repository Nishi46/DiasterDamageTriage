"""Intake's own types: what the router hands the manager and what the manager returns."""

import uuid
from dataclasses import dataclass
from datetime import datetime

from app.domain.enums import LocationSource, SourceType
from app.domain.geo import LonLat
from app.domain.location import ClientLocation


@dataclass(frozen=True, slots=True)
class SubmitReportCommand:
    client_submission_id: str
    text: str | None
    photo: bytes | None
    location: ClientLocation
    submitted_at: datetime
    client_ip: str
    # From the phone's EXIF reader (task 41). The server's own EXIF read fills gaps.
    exif_point: LonLat | None = None
    exif_taken_at: datetime | None = None
    # Only honoured for simulator access (contracts R3, R6).
    simulator: bool = False
    source: SourceType = SourceType.RESIDENT
    simulated_received_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class NewReport:
    id: uuid.UUID
    client_submission_id: str
    source: SourceType
    text: str | None
    photo_key: str | None
    point: LonLat | None
    accuracy_m: float | None
    location_source: LocationSource
    content_hash: str
    photo_taken_at: datetime | None
    submitted_at: datetime
    received_at: datetime | None  # None: the database's now(), equal to created_at


@dataclass(frozen=True, slots=True)
class ReportReceipt:
    report_id: uuid.UUID
    client_submission_id: str
    location_source: LocationSource
    created_at: datetime
    status: str = "received"


@dataclass(frozen=True, slots=True)
class SubmitResult:
    receipt: ReportReceipt
    created: bool


# Requirement 1: the description is optional and at most this long (after trimming).
MAX_TEXT_LENGTH = 2000
