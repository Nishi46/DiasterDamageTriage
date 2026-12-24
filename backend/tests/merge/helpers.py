"""Builders for merge tests: vectors with a chosen similarity, points a chosen distance
apart, and reports with a succeeded extraction, placed through the real manager."""

import copy
import math
import random
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.domain.enums import IncidentStatus, LocationSource
from app.domain.extraction_records import NewSucceededExtraction
from app.domain.geo import LonLat
from app.domain.placement import PlacementResult
from app.extraction.schema import ExtractionOutput
from app.managers.merge_manager import SpatialMergeManager
from app.managers.placement_protocols import MergeManager
from app.models.incidents import Incident, IncidentEvent, IncidentReport, MergeBlock
from app.repositories.extraction_repository import ExtractionRepository
from tests.extraction.fakes import VALID_OUTPUT
from tests.factories import (
    EMBEDDING_DIMENSIONS,
    make_event,
    make_incident,
    make_link,
    make_merge_block,
    make_report,
)

TOWN = LonLat(lon=-121.8747, lat=37.6624)
EMBEDDING_MODEL = "gemini-embedding-001"
_METRES_PER_DEGREE = 111_320.0


def unit_vector(seed: int) -> list[float]:
    rng = random.Random(seed)
    raw = [rng.gauss(0, 1) for _ in range(EMBEDDING_DIMENSIONS)]
    norm = math.sqrt(sum(v * v for v in raw))
    return [v / norm for v in raw]


def similar_vector(base: list[float], similarity: float, seed: int) -> list[float]:
    """A unit vector whose cosine similarity with the unit vector `base` is `similarity`."""
    other = unit_vector(seed)
    dot = sum(a * b for a, b in zip(base, other, strict=True))
    orthogonal = [o - dot * b for o, b in zip(other, base, strict=True)]
    norm = math.sqrt(sum(v * v for v in orthogonal))
    rest = math.sqrt(1 - similarity * similarity)
    return [similarity * b + rest * o / norm for b, o in zip(base, orthogonal, strict=True)]


def vector_with_similarity(similarity: float, seed: int) -> tuple[list[float], list[float]]:
    base = unit_vector(seed)
    return base, similar_vector(base, similarity, seed + 1)


def metres_east(point: LonLat, metres: float) -> LonLat:
    degrees = metres / (_METRES_PER_DEGREE * math.cos(math.radians(point.lat)))
    return LonLat(lon=point.lon + degrees, lat=point.lat)


def ewkt(point: LonLat) -> str:
    return f"SRID=4326;POINT({point.lon} {point.lat})"


@dataclass(frozen=True, slots=True)
class Added:
    report_id: uuid.UUID
    extraction_id: uuid.UUID | None


def add_report(
    session: Session,
    *,
    at: LonLat | None = TOWN,
    received_at: datetime | None = None,
    embedding: list[float] | None = None,
    damage_type: str = "fallen_tree",
    confidence: float = 0.9,
    embedding_model: str = EMBEDDING_MODEL,
    accuracy_m: float | None = 5.0,
    extraction: bool = True,
    **output_changes: Any,
) -> Added:
    """A report and (unless `extraction=False`) one succeeded extraction; flushed only."""
    report = make_report(
        location=None if at is None else ewkt(at),
        location_accuracy_m=None if at is None else accuracy_m,
        location_source=LocationSource.NONE if at is None else LocationSource.GPS,
        received_at=received_at or datetime.now(UTC),
    )
    session.add(report)
    session.flush()
    if not extraction:
        return Added(report.id, None)
    output = copy.deepcopy(VALID_OUTPUT)
    output.update(damage_type=damage_type, confidence=confidence, **output_changes)
    extraction_id = ExtractionRepository(session).insert_succeeded(
        NewSucceededExtraction(
            report_id=report.id,
            model="gemini-2.5-flash",
            prompt_version="v1",
            output=ExtractionOutput.model_validate(output),
            embedding=embedding if embedding is not None else unit_vector(0),
            embedding_model=embedding_model,
            latency_ms=5,
            gemini_calls=1,
        )
    )
    return Added(report.id, extraction_id)


@dataclass(frozen=True, slots=True)
class Placed:
    report_id: uuid.UUID
    result: PlacementResult

    @property
    def incident_id(self) -> uuid.UUID:
        return self.result.incident_id


def place_report(session: Session, manager: MergeManager, **kwargs: Any) -> Placed:
    """`add_report(**kwargs)`, then the real `place`."""
    added = add_report(session, **kwargs)
    result = manager.place(session, added.report_id, added.extraction_id)
    return Placed(added.report_id, result)


def group(
    session: Session,
    report_ids: list[uuid.UUID],
    *,
    damage_type: str | None = "fallen_tree",
    status: IncidentStatus = IncidentStatus.OPEN,
    **incident_overrides: Any,
) -> uuid.UUID:
    """An incident holding these reports, linked by one `create` event, without the manager."""
    fields: dict[str, Any] = {
        "status": status,
        "damage_type": damage_type,
        "report_count": len(report_ids),
    }
    if status is IncidentStatus.MERGED:
        fields["merged_into_id"] = uuid.uuid4()
    fields.update(incident_overrides)
    incident = make_incident(**fields)
    session.add(incident)
    session.flush()
    event = make_event(incident.id)
    session.add(event)
    session.flush()
    for report_id in report_ids:
        session.add(
            make_link(report_id=report_id, incident_id=incident.id, added_by_event_id=event.id)
        )
    session.flush()
    return incident.id


def block(session: Session, first: uuid.UUID, second: uuid.UUID) -> None:
    a, b = sorted((first, second))
    session.add(make_merge_block(report_a_id=a, report_b_id=b))
    session.flush()


class SpyPriority:
    """Records every `recalculate` call; writes nothing."""

    def __init__(self) -> None:
        self.calls: list[list[uuid.UUID]] = []

    def recalculate(self, session: Session, incident_ids: Sequence[uuid.UUID]) -> None:
        self.calls.append(list(incident_ids))


def make_manager(
    priority: SpyPriority | None = None, **settings: Any
) -> tuple[SpatialMergeManager, SpyPriority]:
    spy = priority or SpyPriority()
    return SpatialMergeManager(Settings(_env_file=None, **settings), spy), spy


def count_rows(session: Session) -> dict[str, int]:
    """Row counts of every table the merge engine writes, to prove an error wrote nothing."""
    return {
        model.__tablename__: session.scalar(select(func.count()).select_from(model)) or 0
        for model in (Incident, IncidentEvent, IncidentReport, MergeBlock)
    }


def events(session: Session, incident_id: uuid.UUID) -> list[IncidentEvent]:
    return list(
        session.scalars(
            select(IncidentEvent)
            .where(IncidentEvent.incident_id == incident_id)
            .order_by(IncidentEvent.created_at, IncidentEvent.kind)
        )
    )


def incident_row(session: Session, incident_id: uuid.UUID) -> Incident:
    session.expire_all()
    incident = session.get(Incident, incident_id)
    assert incident is not None
    return incident


def incident_versions(session: Session) -> dict[uuid.UUID, int]:
    return {row.id: row.version for row in session.execute(select(Incident.id, Incident.version))}
