"""The contract's error shape: {"error": {code, message, status, details}}.

Every error the API returns goes through these handlers, so clients only ever
need to read `error.message` (and `error.details` for field-level problems).
"""

import logging
from collections.abc import Mapping, Sequence
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)

VALIDATION_ERROR_CODE = "VALIDATION_ERROR"
INTERNAL_ERROR_CODE = "INTERNAL_ERROR"
VALIDATION_ERROR_MESSAGE = "The request is not valid."
INTERNAL_ERROR_MESSAGE = "Something went wrong on the server."
# FastAPI puts the request part ("query", "body", ...) first in each error location.
_LOCATION_SOURCES = frozenset({"path", "query", "header", "cookie", "body"})


class ErrorDetail(BaseModel):
    field: str
    message: str


class ErrorBody(BaseModel):
    code: str
    message: str
    status: int
    details: list[ErrorDetail] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    error: ErrorBody


class ApiError(Exception):
    """Raised by managers and routers for an expected, client-visible failure."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        status: HTTPStatus,
        details: Sequence[ErrorDetail] = (),
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = list(details)
        # For example Retry-After on a 429.
        self.headers = dict(headers or {})


def error_response(
    *, code: str, message: str, status: int, details: Sequence[ErrorDetail] = ()
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorBody(code=code, message=message, status=status, details=list(details))
    )
    return JSONResponse(status_code=status, content=body.model_dump())


def _code_for_status(status: int) -> str:
    try:
        return HTTPStatus(status).name
    except ValueError:
        return f"HTTP_{status}"


def _field_name(location: Sequence[Any]) -> str:
    parts = [str(part) for part in location]
    if parts and parts[0] in _LOCATION_SOURCES:
        parts = parts[1:]
    return ".".join(parts)


async def _handle_api_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    response = error_response(
        code=exc.code, message=exc.message, status=exc.status, details=exc.details
    )
    response.headers.update(exc.headers)
    return response


async def _handle_http_exception(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    status = exc.status_code
    message = exc.detail if isinstance(exc.detail, str) else HTTPStatus(status).phrase
    response = error_response(code=_code_for_status(status), message=message, status=status)
    if exc.headers:
        response.headers.update(exc.headers)
    return response


async def _handle_validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    details = [
        ErrorDetail(field=_field_name(error.get("loc", ())), message=str(error.get("msg", "")))
        for error in exc.errors()
    ]
    return error_response(
        code=VALIDATION_ERROR_CODE,
        message=VALIDATION_ERROR_MESSAGE,
        status=HTTPStatus.UNPROCESSABLE_ENTITY,
        details=details,
    )


async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return error_response(
        code=INTERNAL_ERROR_CODE,
        message=INTERNAL_ERROR_MESSAGE,
        status=HTTPStatus.INTERNAL_SERVER_ERROR,
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _handle_api_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(Exception, _handle_unexpected)
