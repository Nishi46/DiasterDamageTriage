from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.api.deps import get_health_manager
from app.api.schemas.health import HealthResponse
from app.domain.health import HealthStatus
from app.managers.health_manager import HealthManager

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={HTTPStatus.SERVICE_UNAVAILABLE.value: {"model": HealthResponse}},
)
def health(
    response: Response, manager: Annotated[HealthManager, Depends(get_health_manager)]
) -> HealthResponse:
    report = manager.check()
    if report.status is HealthStatus.DEGRADED:
        response.status_code = HTTPStatus.SERVICE_UNAVAILABLE
    return HealthResponse.from_report(report)
