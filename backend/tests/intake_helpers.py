"""Shared builders for the intake manager and API tests."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import LocationSource
from app.domain.geo import BBox, LonLat
from app.domain.intake import SubmitReportCommand
from app.domain.location import ClientLocation, LocationRules
from app.managers.intake_manager import IntakeManager
from app.media.local import LocalMediaStore
from app.media.photo import PhotoLimits, PhotoProcessor
from app.media.store import MediaStore
from app.queue.base import Queue
from app.queue.postgres import PostgresQueue
from app.rate_limit import RateLimiter

TOWN_BBOX = BBox(min_lon=-121.95, min_lat=37.61, max_lon=-121.80, max_lat=37.71)
IN_TOWN = LonLat(lon=-121.8747, lat=37.6624)
ELSEWHERE = LonLat(lon=-122.4194, lat=37.7749)
LOCATION_RULES = LocationRules(
    bbox=TOWN_BBOX,
    manual_pin_accuracy_m=30,
    exif_max_age=timedelta(hours=48),
    exif_assumed_accuracy_m=50,
)
PHOTO_LIMITS = PhotoLimits(
    max_bytes=10 * 1024 * 1024,
    max_pixels=40_000_000,
    max_side_px=1600,
    jpeg_quality=85,
    tz=ZoneInfo("America/Los_Angeles"),
)


def local_media(root: Path) -> LocalMediaStore:
    return LocalMediaStore(root=root, public_base_url="/media")


def build_manager(
    session: Session,
    session_factory: sessionmaker[Session],
    media: MediaStore,
    *,
    limiter: RateLimiter | None = None,
    queue: Queue | None = None,
) -> IntakeManager:
    return IntakeManager(
        session=session,
        queue=queue or PostgresQueue(session_factory, Settings(_env_file=None)),
        media=media,
        photos=PhotoProcessor(PHOTO_LIMITS),
        limiter=limiter or RateLimiter({"intake": 10}),
        location_rules=LOCATION_RULES,
        town_name="Pleasanton",
    )


def command(**overrides: Any) -> SubmitReportCommand:
    base = SubmitReportCommand(
        client_submission_id=str(uuid.uuid4()),
        text="Large oak down across Main St",
        photo=None,
        location=ClientLocation(LocationSource.GPS, IN_TOWN, 12.0),
        submitted_at=datetime.now(UTC),
        client_ip="203.0.113.7",
    )
    return replace(base, **overrides)
