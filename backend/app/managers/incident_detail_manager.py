"""The incident detail page's read (Feature 7): follow a merge chain to the survivor, read its
reports and events, and build the detail with the pure rules in `app.domain.incident_detail`.
Read-only; never commits."""

import logging
import uuid
from datetime import datetime
from http import HTTPStatus
from typing import Protocol

from app.api.errors import ApiError
from app.domain import error_codes
from app.domain.incident_detail import (
    MAX_MERGE_CHAIN_STEPS,
    ActiveLink,
    ChainStep,
    DetailEventRow,
    DetailHeader,
    DetailReportRow,
    IncidentDetail,
    MergeChainInvalid,
    WorkOrderSummary,
    build_detail,
    follow_merge_chain,
)
from app.domain.incidents import PriorityScale

logger = logging.getLogger(__name__)


class DetailReader(Protocol):
    def incident(self, incident_id: uuid.UUID) -> DetailHeader | None: ...

    def chain_step(self, incident_id: uuid.UUID) -> ChainStep | None: ...

    def reports(self, incident_id: uuid.UUID) -> list[DetailReportRow]: ...

    def links(self, incident_id: uuid.UUID) -> list[ActiveLink]: ...

    def events(self, incident_id: uuid.UUID) -> list[DetailEventRow]: ...

    def submitted_times(self, report_ids: list[uuid.UUID]) -> dict[uuid.UUID, datetime]: ...


class WorkOrderSummaryReader(Protocol):
    """Feature 8 swaps its repository in at `app/api/deps.py`; built per request."""

    def summary_for(self, incident_id: uuid.UUID) -> WorkOrderSummary | None: ...


class NoWorkOrders:
    """Until Feature 8: no incident has a work order."""

    def summary_for(self, incident_id: uuid.UUID) -> WorkOrderSummary | None:
        return None


def _not_found() -> ApiError:
    return ApiError(
        code=error_codes.INCIDENT_NOT_FOUND,
        message="There's no incident with that ID.",
        status=HTTPStatus.NOT_FOUND,
    )


class IncidentDetailManager:
    def __init__(
        self,
        *,
        repository: DetailReader,
        work_orders: WorkOrderSummaryReader,
        priority_scale: PriorityScale,
        min_confidence: float,
        max_chain_steps: int = MAX_MERGE_CHAIN_STEPS,
    ) -> None:
        self._repository = repository
        self._work_orders = work_orders
        self._priority_scale = priority_scale
        self._min_confidence = min_confidence
        self._max_chain_steps = max_chain_steps

    def get(self, incident_id: uuid.UUID) -> IncidentDetail:
        survivor_id, redirected_from = self._resolve(incident_id)
        header = self._repository.incident(survivor_id)
        if header is None:
            raise _not_found()
        reports = self._repository.reports(survivor_id)
        events = self._repository.events(survivor_id)
        matched = [
            uuid.UUID(value)
            for e in events
            if isinstance(value := e.evidence.get("matched_report_id"), str)
        ]
        return build_detail(
            header=header,
            redirected_from=redirected_from,
            reports=reports,
            links=self._repository.links(survivor_id),
            events=events,
            matched_times=self._repository.submitted_times(matched),
            min_confidence=self._min_confidence,
            max_score=self._priority_scale.max_score(),
            work_order=self._work_orders.summary_for(survivor_id),
        )

    def _resolve(self, incident_id: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID | None]:
        try:
            return follow_merge_chain(
                incident_id, self._repository.chain_step, self._max_chain_steps
            )
        except LookupError as err:
            raise _not_found() from err
        except MergeChainInvalid as err:
            logger.error(
                "Merge chain from incident %s is invalid: %s",
                incident_id,
                " -> ".join(str(i) for i in err.chain),
            )
            raise ApiError(
                code=error_codes.MERGE_CHAIN_INVALID,
                message="This incident's merge history is broken. It has been logged.",
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            ) from err
