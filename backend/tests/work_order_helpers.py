"""Shared builders for the work order manager, API and concurrency tests."""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.domain.enums import EventKind
from app.extraction.providers.base import VisionModel
from app.managers.work_order_manager import WorkOrderManager
from app.models.incidents import Incident, IncidentEvent
from app.models.work_orders import WorkOrder, WorkOrderLlmCall
from app.work_orders.description import DescriptionWriter, load_work_order_prompt
from app.work_orders.rules import DEFAULT_RULES_PATH, load_work_order_rules
from tests.factories import ReportSpec, default_raw_output, seed_incident

RULES = load_work_order_rules(DEFAULT_RULES_PATH)
ACTOR = "Sam"
MAPLE = "near the school on Maple"


def work_order_settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)


def make_writer(model: VisionModel | None = None) -> DescriptionWriter:
    return DescriptionWriter(model, load_work_order_prompt("wo-v1"))


def make_work_order_manager(
    session: Session, model: VisionModel | None = None, **settings: Any
) -> WorkOrderManager:
    return WorkOrderManager(
        session=session,
        rules=RULES,
        writer=make_writer(model),
        settings=work_order_settings(**settings),
    )


def spec(**output: Any) -> ReportSpec:
    hazards = {
        "road_blocked": False,
        "live_wire": False,
        "structure_hit": False,
        "vehicle_involved": False,
        "water_depth": "none",
    }
    hazards.update(output.pop("hazards", {}))
    return ReportSpec(extraction_raw_output=default_raw_output(hazards=hazards, **output))


def seed_open(
    session: Session, reports: Sequence[ReportSpec] | None = None, **incident: Any
) -> uuid.UUID:
    """A committed open incident (the manager ends its read transaction with a rollback)."""
    seeded = seed_incident(
        session,
        reports=reports or (spec(hazards={"road_blocked": True}, location_hint=MAPLE),),
        **{"priority": 60, **incident},
    )
    session.commit()
    return seeded.id


def incident_version(session: Session, incident_id: uuid.UUID) -> int:
    session.expire_all()
    version: int = session.execute(
        select(Incident.version).where(Incident.id == incident_id)
    ).scalar_one()
    return version


def bump_incident(session: Session, incident_id: uuid.UUID, **values: Any) -> None:
    session.execute(
        update(Incident)
        .where(Incident.id == incident_id)
        .values(version=Incident.version + 1, **values)
    )
    session.commit()


def work_order_events(session: Session, incident_id: uuid.UUID) -> list[IncidentEvent]:
    session.expire_all()
    return list(
        session.scalars(
            select(IncidentEvent)
            .where(
                IncidentEvent.incident_id == incident_id,
                IncidentEvent.kind.in_([k.value for k in EventKind if k.startswith("work_order")]),
            )
            .order_by(IncidentEvent.created_at)
        )
    )


def count_orders(session: Session, incident_id: uuid.UUID) -> int:
    count: int = session.execute(
        select(func.count()).select_from(WorkOrder).where(WorkOrder.incident_id == incident_id)
    ).scalar_one()
    return count


def llm_calls(session: Session) -> list[WorkOrderLlmCall]:
    session.expire_all()
    return list(session.scalars(select(WorkOrderLlmCall)))
