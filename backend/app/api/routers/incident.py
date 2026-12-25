"""The incident page (Feature 7): one incident's detail and the dispatcher's four actions.

Every route needs the dispatcher cookie; the actions also take the session's display name,
which goes into the event evidence as `actor_name` (never from the request body).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import (
    DispatcherDep,
    JsonBodyDep,
    get_incident_action_manager,
    get_incident_detail_manager,
    require_dispatcher,
)
from app.api.schemas.incident_detail import (
    CloseRequest,
    IncidentDetailResponse,
    IncidentStatusResponse,
    ReopenRequest,
    SplitRequest,
    SplitResponse,
    UndoMergeRequest,
    UndoMergeResponse,
)
from app.managers.incident_action_manager import IncidentActionManager
from app.managers.incident_detail_manager import IncidentDetailManager

router = APIRouter(
    prefix="/incident", tags=["incident"], dependencies=[Depends(require_dispatcher)]
)

DetailDep = Annotated[IncidentDetailManager, Depends(get_incident_detail_manager)]
ActionsDep = Annotated[IncidentActionManager, Depends(get_incident_action_manager)]


@router.get("", response_model=IncidentDetailResponse)
def get_incident(
    id: Annotated[uuid.UUID, Query()],
    manager: DetailDep,
) -> IncidentDetailResponse:
    return IncidentDetailResponse.from_detail(manager.get(id))


@router.post("/split", response_model=SplitResponse, dependencies=[JsonBodyDep])
def split_incident(
    body: SplitRequest, actions: ActionsDep, dispatcher: DispatcherDep
) -> SplitResponse:
    outcome = actions.split(
        incident_id=body.incident_id,
        report_ids=body.report_ids,
        expected_version=body.expected_version,
        actor_name=dispatcher.display_name,
    )
    return SplitResponse.from_outcome(outcome)


@router.post("/undo-merge", response_model=UndoMergeResponse, dependencies=[JsonBodyDep])
def undo_merge(
    body: UndoMergeRequest, actions: ActionsDep, dispatcher: DispatcherDep
) -> UndoMergeResponse:
    outcome = actions.undo(
        incident_id=body.incident_id,
        event_id=body.event_id,
        expected_version=body.expected_version,
        actor_name=dispatcher.display_name,
    )
    return UndoMergeResponse.from_outcome(outcome)


@router.post("/close", response_model=IncidentStatusResponse, dependencies=[JsonBodyDep])
def close_incident(
    body: CloseRequest, actions: ActionsDep, dispatcher: DispatcherDep
) -> IncidentStatusResponse:
    outcome = actions.close(
        incident_id=body.incident_id,
        expected_version=body.expected_version,
        reason=body.reason,
        note=body.note,
        actor_name=dispatcher.display_name,
    )
    return IncidentStatusResponse.from_outcome(outcome)


@router.post("/reopen", response_model=IncidentStatusResponse, dependencies=[JsonBodyDep])
def reopen_incident(
    body: ReopenRequest, actions: ActionsDep, dispatcher: DispatcherDep
) -> IncidentStatusResponse:
    outcome = actions.reopen(
        incident_id=body.incident_id,
        expected_version=body.expected_version,
        actor_name=dispatcher.display_name,
    )
    return IncidentStatusResponse.from_outcome(outcome)
