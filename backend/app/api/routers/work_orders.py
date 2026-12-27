"""Work orders (Feature 8): draft, read, edit, refresh, approve and reject.

Every route needs the dispatcher cookie. `actor_name` is the session's display name, never
from the body. Nothing here dispatches anything: approval only records the decision.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import DispatcherDep, JsonBodyDep, get_work_order_manager, require_dispatcher
from app.api.schemas.work_orders import (
    DraftRequest,
    DraftResponse,
    RefreshResponse,
    RejectRequest,
    UpdateRequest,
    VersionedRequest,
    WorkOrderViewResponse,
)
from app.managers.work_order_manager import WorkOrderManager

router = APIRouter(
    prefix="/work-order", tags=["work-order"], dependencies=[Depends(require_dispatcher)]
)

ManagerDep = Annotated[WorkOrderManager, Depends(get_work_order_manager)]


@router.post("/draft", response_model=DraftResponse, dependencies=[JsonBodyDep])
def draft_work_order(
    body: DraftRequest, manager: ManagerDep, dispatcher: DispatcherDep
) -> DraftResponse:
    """200 with `created: false` when a draft already exists (the same body either way)."""
    outcome = manager.draft(body.incident_id, actor_name=dispatcher.display_name)
    return DraftResponse.from_outcome(outcome)


@router.get("", response_model=WorkOrderViewResponse)
def get_work_order(id: Annotated[uuid.UUID, Query()], manager: ManagerDep) -> WorkOrderViewResponse:
    return WorkOrderViewResponse.from_view(manager.read(id))


@router.post("/update", response_model=WorkOrderViewResponse, dependencies=[JsonBodyDep])
def update_work_order(body: UpdateRequest, manager: ManagerDep) -> WorkOrderViewResponse:
    view = manager.update(body.id, version=body.version, edits=body.edits())
    return WorkOrderViewResponse.from_view(view)


@router.post("/refresh", response_model=RefreshResponse, dependencies=[JsonBodyDep])
def refresh_work_order(body: VersionedRequest, manager: ManagerDep) -> RefreshResponse:
    return RefreshResponse.from_outcome(manager.refresh(body.id, version=body.version))


@router.post("/approve", response_model=WorkOrderViewResponse, dependencies=[JsonBodyDep])
def approve_work_order(
    body: VersionedRequest, manager: ManagerDep, dispatcher: DispatcherDep
) -> WorkOrderViewResponse:
    view = manager.approve(body.id, version=body.version, actor_name=dispatcher.display_name)
    return WorkOrderViewResponse.from_view(view)


@router.post("/reject", response_model=WorkOrderViewResponse, dependencies=[JsonBodyDep])
def reject_work_order(
    body: RejectRequest, manager: ManagerDep, dispatcher: DispatcherDep
) -> WorkOrderViewResponse:
    view = manager.reject(
        body.id, version=body.version, reason=body.reason, actor_name=dispatcher.display_name
    )
    return WorkOrderViewResponse.from_view(view)
