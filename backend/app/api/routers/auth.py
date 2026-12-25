from http import HTTPStatus
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Request, Response

from app.api.deps import SESSION_COOKIE_NAME, DispatcherDep, JsonBodyDep, get_auth_manager
from app.api.errors import VALIDATION_ERROR_CODE, VALIDATION_ERROR_MESSAGE, ApiError, ErrorDetail
from app.api.schemas.auth import LoginRequest, SessionResponse
from app.config import Settings, get_settings
from app.domain.auth import LoginFailure, LoginRejected
from app.managers.auth_manager import AuthManager

router = APIRouter(prefix="/auth", tags=["auth"])

_SAME_SITE: Final[Literal["lax"]] = "lax"
_UNKNOWN_CLIENT = "unknown"


def _rejection_error(rejected: LoginRejected) -> ApiError:
    match rejected.reason:
        case LoginFailure.INVALID_PASSWORD:
            return ApiError(
                code=LoginFailure.INVALID_PASSWORD,
                message="That password isn't right.",
                status=HTTPStatus.UNAUTHORIZED,
            )
        case LoginFailure.RATE_LIMITED:
            return ApiError(
                code=LoginFailure.RATE_LIMITED,
                message="Too many attempts. Try again in a minute.",
                status=HTTPStatus.TOO_MANY_REQUESTS,
                headers={"Retry-After": str(rejected.retry_after_s or 60)},
            )
        case LoginFailure.LOGIN_DISABLED:
            return ApiError(
                code=LoginFailure.LOGIN_DISABLED,
                message="Dispatcher sign-in is turned off on this server.",
                status=HTTPStatus.SERVICE_UNAVAILABLE,
            )
        case LoginFailure.INVALID_DISPLAY_NAME:
            return ApiError(
                code=VALIDATION_ERROR_CODE,
                message=VALIDATION_ERROR_MESSAGE,
                status=HTTPStatus.UNPROCESSABLE_ENTITY,
                details=[ErrorDetail(field="display_name", message="Enter 1 to 40 characters.")],
            )


@router.post("/login", response_model=SessionResponse, dependencies=[JsonBodyDep])
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    manager: Annotated[AuthManager, Depends(get_auth_manager)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SessionResponse:
    # Behind Render and Cloudflare this is the real client only when uvicorn runs with
    # --proxy-headers (see the live-map plan's Risks).
    client_ip = request.client.host if request.client else _UNKNOWN_CLIENT
    result = manager.login(body.password, body.display_name, client_ip)
    if isinstance(result, LoginRejected):
        raise _rejection_error(result)
    response.set_cookie(
        SESSION_COOKIE_NAME,
        result.token,
        max_age=settings.session_ttl_h * 3600,
        path="/",
        httponly=True,
        samesite=_SAME_SITE,
        secure=settings.cookie_secure,
    )
    return SessionResponse.from_session(result.session)


@router.post("/logout", status_code=HTTPStatus.NO_CONTENT, dependencies=[JsonBodyDep])
def logout(settings: Annotated[Settings, Depends(get_settings)]) -> Response:
    # Works without a session: signing out should never fail.
    response = Response(status_code=HTTPStatus.NO_CONTENT)
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite=_SAME_SITE,
        secure=settings.cookie_secure,
    )
    return response


@router.get("/me", response_model=SessionResponse)
def me(session: DispatcherDep) -> SessionResponse:
    return SessionResponse.from_session(session)
