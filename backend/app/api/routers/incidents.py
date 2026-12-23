from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_incident_query_manager, require_dispatcher
from app.api.schemas.incidents import (
    IncidentListRequest,
    IncidentListResponse,
    IncidentMapRequest,
    IncidentMapResponse,
)
from app.managers.incident_query_manager import IncidentQueryManager

router = APIRouter(
    prefix="/incidents", tags=["incidents"], dependencies=[Depends(require_dispatcher)]
)

ManagerDep = Annotated[IncidentQueryManager, Depends(get_incident_query_manager)]


@router.post("/list", response_model=IncidentListResponse)
def list_incidents(body: IncidentListRequest, manager: ManagerDep) -> IncidentListResponse:
    result = manager.list(body.filter.to_domain(), body.domain_sort(), body.offset, body.limit)
    return IncidentListResponse.from_result(result)


@router.post("/map", response_model=IncidentMapResponse)
def map_incidents(body: IncidentMapRequest, manager: ManagerDep) -> IncidentMapResponse:
    return IncidentMapResponse.from_result(manager.map(body.filter.to_domain()))
