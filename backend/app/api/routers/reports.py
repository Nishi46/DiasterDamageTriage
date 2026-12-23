"""POST /api/v1/reports: the resident's report (intake requirements 4-11).

The body is parsed here, by hand, after the access and size checks: FastAPI would read and
parse a declared form before any dependency runs, which would make "401 before any photo is
read" (contracts R11) impossible once task 10 adds the passcode.
"""

from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.types import Message, Receive

from app.api.deps import get_intake_manager
from app.api.errors import ApiError, ErrorResponse
from app.api.intake_access import IntakeAccess, get_intake_access
from app.api.schemas.reports import ReportForm, ReportReceiptResponse
from app.config import Settings, get_settings
from app.domain import error_codes
from app.managers.intake_manager import IntakeManager

router = APIRouter(tags=["reports"])

PHOTO_FIELD = "photo"
MAX_FORM_FIELDS = 20
# Room for the text fields and multipart framing on top of the largest allowed photo.
FORM_OVERHEAD_BYTES = 64 * 1024
UNKNOWN_CLIENT = "unknown"


class _BodyTooLarge(Exception):
    """The streamed body passed the limit, whatever its headers said."""


def _too_large(settings: Settings) -> ApiError:
    return ApiError(
        code=error_codes.PAYLOAD_TOO_LARGE,
        message=error_codes.photo_too_large_message(settings.max_photo_bytes),
        status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
    )


def _body_limit(settings: Settings) -> int:
    return settings.max_photo_bytes + FORM_OVERHEAD_BYTES


def _check_content_length(request: Request, settings: Settings) -> None:
    # A cheap early refusal for honest clients; the streamed count below is the real limit.
    raw = request.headers.get("content-length")
    if raw is None:
        return
    try:
        length = int(raw)
    except ValueError:
        return
    if length > _body_limit(settings):
        raise _too_large(settings)


def _counting_receive(receive: Receive, limit: int) -> Receive:
    """Wrap the ASGI receive so a chunked or lying body stops at `limit` bytes."""
    seen = 0

    async def counted() -> Message:
        nonlocal seen
        message = await receive()
        if message["type"] == "http.request":
            seen += len(message.get("body", b""))
            if seen > limit:
                raise _BodyTooLarge
        return message

    return counted


def _validation_error(field: str, message: str) -> RequestValidationError:
    return RequestValidationError([{"loc": (field,), "msg": message, "type": "value_error"}])


@router.post(
    "/reports",
    status_code=HTTPStatus.CREATED,
    response_model=ReportReceiptResponse,
    responses={
        HTTPStatus.OK.value: {"model": ReportReceiptResponse, "description": "A repeat submission"},
        HTTPStatus.REQUEST_ENTITY_TOO_LARGE.value: {"model": ErrorResponse},
        HTTPStatus.UNSUPPORTED_MEDIA_TYPE.value: {"model": ErrorResponse},
        HTTPStatus.UNPROCESSABLE_ENTITY.value: {"model": ErrorResponse},
        HTTPStatus.TOO_MANY_REQUESTS.value: {"model": ErrorResponse},
    },
)
async def create_report(
    request: Request,
    response: Response,
    access: Annotated[IntakeAccess, Depends(get_intake_access)],
    settings: Annotated[Settings, Depends(get_settings)],
    manager: Annotated[IntakeManager, Depends(get_intake_manager)],
) -> ReportReceiptResponse:
    _check_content_length(request, settings)
    limited = Request(
        request.scope, receive=_counting_receive(request.receive, _body_limit(settings))
    )
    try:
        async with limited.form(max_files=1, max_fields=MAX_FORM_FIELDS) as form:
            upload = form.get(PHOTO_FIELD)
            if upload is not None and not isinstance(upload, UploadFile):
                raise _validation_error(PHOTO_FIELD, "must be a file")
            if (
                upload is not None
                and upload.size is not None
                and upload.size > settings.max_photo_bytes
            ):
                raise _too_large(settings)
            photo = await upload.read() if upload is not None else None
            data: dict[str, Any] = {
                key: value
                for key, value in form.multi_items()
                if key != PHOTO_FIELD and isinstance(value, str)
            }
    except _BodyTooLarge:
        raise _too_large(settings) from None
    photo = photo or None  # an empty file part counts as no photo
    try:
        parsed = ReportForm.parse(data, simulator=access.simulator, has_photo=photo is not None)
    except ValidationError as err:
        raise RequestValidationError(err.errors(include_url=False)) from None

    command = parsed.to_command(
        photo=photo,
        client_ip=request.client.host if request.client else UNKNOWN_CLIENT,
        simulator=access.simulator,
    )
    # Pillow and the database are blocking; keep them off the event loop.
    result = await run_in_threadpool(manager.submit, command)
    if not result.created:
        response.status_code = HTTPStatus.OK
    return ReportReceiptResponse.from_receipt(result.receipt)
