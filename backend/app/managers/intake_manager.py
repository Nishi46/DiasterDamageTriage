"""One resident report, from upload to queued extraction (intake requirements 7-11).

Order: repeat check (a repeat is free) → rate limit → photo checks → location → store the
photo → one transaction (insert the report + enqueue extract_report) → commit. Anything that
fails after the photo is stored rolls back and deletes the photo on a best-effort basis.
"""

import logging
import uuid
from datetime import UTC, datetime
from http import HTTPStatus

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.db.errors import is_unique_violation
from app.domain import error_codes
from app.domain.content_hash import content_hash
from app.domain.enums import SourceType
from app.domain.intake import NewReport, SubmitReportCommand, SubmitResult
from app.domain.location import ExifFacts, LocationRules, OutsideServiceArea, resolve_location
from app.media.photo import PhotoProcessor, PhotoTooLarge, ProcessedPhoto, UnsupportedPhoto
from app.media.store import MediaStore
from app.queue.base import Queue
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.rate_limit import RateLimiter
from app.repositories.report_repository import ReportRepository

logger = logging.getLogger(__name__)

INTAKE_BUCKET = "intake"
CLIENT_SUBMISSION_UNIQUE_INDEX = "idx_reports_client_submission_id_unique"
PHOTO_CONTENT_TYPE = "image/jpeg"


def photo_key(report_id: uuid.UUID) -> str:
    return f"reports/{report_id}/photo.jpg"


def _is_repeat_submission(err: IntegrityError) -> bool:
    return is_unique_violation(err, CLIENT_SUBMISSION_UNIQUE_INDEX)


class IntakeManager:
    def __init__(
        self,
        *,
        session: Session,
        queue: Queue,
        media: MediaStore,
        photos: PhotoProcessor,
        limiter: RateLimiter,
        location_rules: LocationRules,
        town_name: str,
    ) -> None:
        self._session = session
        self._reports = ReportRepository(session)
        self._queue = queue
        self._media = media
        self._photos = photos
        self._limiter = limiter
        self._location_rules = location_rules
        self._town_name = town_name

    def submit(self, command: SubmitReportCommand) -> SubmitResult:
        existing = self._reports.by_client_submission_id(command.client_submission_id)
        if existing is not None:
            return SubmitResult(receipt=existing, created=False)
        if not command.simulator:
            self._check_rate_limit(command.client_ip)

        processed = self._process_photo(command.photo)
        exif = self._exif_facts(command, processed)
        received_at = command.simulated_received_at if command.simulator else None
        try:
            location = resolve_location(
                command.location,
                exif,
                received_at=received_at or datetime.now(UTC),
                rules=self._location_rules,
            )
        except OutsideServiceArea:
            raise ApiError(
                code=error_codes.OUTSIDE_SERVICE_AREA,
                message=f"That location is outside {self._town_name}. "
                f"Reports can only be sent for damage in {self._town_name}.",
                status=HTTPStatus.UNPROCESSABLE_ENTITY,
            ) from None

        report_id = uuid.uuid4()
        key = photo_key(report_id) if processed is not None else None
        new_report = NewReport(
            id=report_id,
            client_submission_id=command.client_submission_id,
            source=command.source if command.simulator else SourceType.RESIDENT,
            text=command.text,
            photo_key=key,
            point=location.point,
            accuracy_m=location.accuracy_m,
            location_source=location.source,
            # Hash the photo as uploaded, not the re-encoded JPEG (contracts R5).
            content_hash=content_hash(command.text, command.photo, None),
            photo_taken_at=exif.taken_at,
            submitted_at=command.submitted_at,
            received_at=received_at,
        )
        if processed is not None and key is not None:
            self._media.put(key, processed.jpeg, PHOTO_CONTENT_TYPE)
        return self._save(new_report)

    def _save(self, new_report: NewReport) -> SubmitResult:
        try:
            receipt = self._reports.insert(new_report)
            self._queue.enqueue(
                self._session,
                EXTRACT_REPORT_TOPIC,
                {"report_id": str(new_report.id)},
                str(new_report.id),
            )
            self._session.commit()
        except IntegrityError as err:
            self._abandon(new_report.photo_key)
            if _is_repeat_submission(err):
                # Lost the race with a concurrent attempt carrying the same ID.
                winner = self._reports.by_client_submission_id(new_report.client_submission_id)
                if winner is not None:
                    return SubmitResult(receipt=winner, created=False)
            raise
        except BaseException:
            self._abandon(new_report.photo_key)
            raise
        return SubmitResult(receipt=receipt, created=True)

    def _abandon(self, key: str | None) -> None:
        self._session.rollback()
        if key is None:
            return
        try:
            self._media.delete(key)
        except Exception:
            # A photo with no report is acceptable; log the key so it can be cleaned up.
            logger.exception("Couldn't delete orphaned photo %s after a failed submission", key)

    def _check_rate_limit(self, client_ip: str) -> None:
        decision = self._limiter.hit(INTAKE_BUCKET, client_ip)
        if not decision.allowed:
            raise ApiError(
                code=error_codes.RATE_LIMITED,
                message="Too many reports from this connection. Try again in a minute.",
                status=HTTPStatus.TOO_MANY_REQUESTS,
                headers={"Retry-After": str(decision.retry_after_s)},
            )

    def _process_photo(self, photo: bytes | None) -> ProcessedPhoto | None:
        if photo is None:
            return None
        try:
            return self._photos.process(photo)
        except PhotoTooLarge:
            raise ApiError(
                code=error_codes.PAYLOAD_TOO_LARGE,
                message=error_codes.photo_too_large_message(self._photos.max_bytes),
                status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            ) from None
        except UnsupportedPhoto:
            raise ApiError(
                code=error_codes.UNSUPPORTED_MEDIA_TYPE,
                message="That file isn't a photo we can read. Use a JPEG, PNG, WebP or HEIC photo.",
                status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
            ) from None

    @staticmethod
    def _exif_facts(command: SubmitReportCommand, processed: ProcessedPhoto | None) -> ExifFacts:
        # The phone reads EXIF before shrinking (which strips it); the server's own read of the
        # upload fills whatever the phone didn't send.
        server = processed.exif if processed is not None else ExifFacts()
        return ExifFacts(
            point=command.exif_point or server.point,
            taken_at=command.exif_taken_at or server.taken_at,
        )
