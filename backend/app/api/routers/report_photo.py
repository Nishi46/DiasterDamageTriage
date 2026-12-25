"""`GET /report/photo`: a report's photo for the dispatcher (Feature 7). The only way to a
photo: there is no public media URL, so photos stay behind the session cookie."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import get_report_photo_manager, require_dispatcher
from app.config import Settings, get_settings
from app.managers.report_photo_manager import ReportPhotoManager

# Intake re-encodes every photo as JPEG (app/media/photo.py).
PHOTO_CONTENT_TYPE = "image/jpeg"

router = APIRouter(
    prefix="/report", tags=["report photo"], dependencies=[Depends(require_dispatcher)]
)


@router.get(
    "/photo",
    response_class=Response,
    responses={200: {"content": {PHOTO_CONTENT_TYPE: {}}}},
)
def report_photo(
    report_id: Annotated[uuid.UUID, Query()],
    manager: Annotated[ReportPhotoManager, Depends(get_report_photo_manager)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    return Response(
        content=manager.photo(report_id),
        media_type=PHOTO_CONTENT_TYPE,
        headers={
            "Cache-Control": f"private, max-age={settings.report_photo_cache_max_age_s}",
            "X-Content-Type-Options": "nosniff",
        },
    )
