"""A report's photo for the dispatcher (Feature 7). Photos are private: they are only ever
read through this manager, behind dispatcher login, never from a public URL."""

import uuid
from http import HTTPStatus

from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.domain import error_codes
from app.media.store import InvalidMediaKey, MediaNotFound, MediaStore
from app.repositories.report_repository import ReportRepository


class ReportPhotoManager:
    def __init__(self, *, session: Session, media: MediaStore) -> None:
        self._reports = ReportRepository(session)
        self._media = media

    def photo(self, report_id: uuid.UUID) -> bytes:
        """404 for no report, a deleted report, no photo, or a file that's gone."""
        key = self._reports.photo_key(report_id)
        if key is None:
            raise _not_found()
        try:
            return self._media.get(key)
        except (MediaNotFound, InvalidMediaKey) as err:
            raise _not_found() from err


def _not_found() -> ApiError:
    return ApiError(
        code=error_codes.PHOTO_NOT_FOUND,
        message="There's no photo for that report.",
        status=HTTPStatus.NOT_FOUND,
    )
