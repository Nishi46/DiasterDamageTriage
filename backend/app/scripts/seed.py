"""Sample data for UI work: `python -m app.scripts.seed`.

Inserts 5 made-up reports (each with a succeeded extraction) grouped into
3 open incidents, with the `create` and `merge` events and `incident_reports`
links that the merger would have written. The priorities come from the ranking
rules (Feature 6), scored in the same transaction. Every row has a fixed ID
derived from SEED_NAMESPACE and is inserted with ON CONFLICT DO NOTHING, and
the rescore writes only what changed, so running the script again changes nothing.

All reports are fictional. The town isn't decided yet, so the points sit
around an arbitrary placeholder centre.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_session_factory
from app.domain.enums import (
    Actor,
    DamageType,
    EventKind,
    ExtractionStatus,
    IncidentStatus,
    LocationSource,
    Severity,
    SourceType,
    WaterDepth,
)
from app.extraction.schema import ExtractionOutput, Hazards
from app.managers.priority_manager import DefaultPriorityManager
from app.models.incidents import Incident, IncidentEvent, IncidentReport
from app.models.reports import Report, ReportExtraction
from app.priority.rules import load_rules

logger = logging.getLogger(__name__)

SEED_NAMESPACE = uuid.UUID("5eed0000-0000-4000-8000-000000000000")
SEED_MODEL = "seed"
SEED_PROMPT_VERSION = "seed"
GPS_ACCURACY_M = 8.0
SEED_CONFIDENCE = 0.9


def seed_id(name: str) -> uuid.UUID:
    return uuid.uuid5(SEED_NAMESPACE, name)


def _point(lon: float, lat: float) -> str:
    return f"SRID=4326;POINT({lon} {lat})"


@dataclass(frozen=True)
class SeedReport:
    key: str
    text: str
    lon: float
    lat: float
    minutes_ago: int
    damage_type: DamageType
    severity: Severity
    hazards: Hazards

    def output(self) -> ExtractionOutput:
        return ExtractionOutput(
            damage_type=self.damage_type,
            severity=self.severity,
            hazards=self.hazards,
            summary=self.text,
            location_hint=None,
            people_in_danger=False,
            confidence=SEED_CONFIDENCE,
        )


@dataclass(frozen=True)
class SeedMerge:
    report_key: str
    distance_m: float
    similarity: float
    time_gap_s: int


@dataclass(frozen=True)
class SeedIncident:
    key: str
    damage_type: DamageType
    first_report_key: str
    merges: tuple[SeedMerge, ...]
    lon: float
    lat: float
    radius_m: float


def _report(
    key: str,
    text: str,
    lon: float,
    lat: float,
    minutes_ago: int,
    extraction: tuple[DamageType, Severity, Hazards],
) -> SeedReport:
    damage_type, severity, hazards = extraction
    return SeedReport(
        key=key,
        text=text,
        lon=lon,
        lat=lat,
        minutes_ago=minutes_ago,
        damage_type=damage_type,
        severity=severity,
        hazards=hazards,
    )


def _hazards(
    *,
    road_blocked: bool = False,
    live_wire: bool = False,
    water_depth: WaterDepth = WaterDepth.NONE,
) -> Hazards:
    return Hazards(
        road_blocked=road_blocked,
        live_wire=live_wire,
        structure_hit=False,
        vehicle_involved=False,
        water_depth=water_depth,
    )


TREE_BLOCKING_ROAD = (DamageType.FALLEN_TREE, Severity.HIGH, _hazards(road_blocked=True))
SHALLOW_FLOOD = (DamageType.FLOODING, Severity.MEDIUM, _hazards(water_depth=WaterDepth.SHALLOW))
LINE_DOWN = (DamageType.DOWNED_LINE, Severity.HIGH, _hazards(live_wire=True))

REPORTS = (
    _report(
        "report-1",
        "Big oak fell across Maple St, both lanes blocked",
        lon=-121.8747,
        lat=37.6624,
        minutes_ago=95,
        extraction=TREE_BLOCKING_ROAD,
    ),
    _report(
        "report-2",
        "Tree down on Maple near the bakery, cars turning around",
        lon=-121.8744,
        lat=37.6626,
        minutes_ago=80,
        extraction=TREE_BLOCKING_ROAD,
    ),
    _report(
        "report-3",
        "Water over the road at the river underpass, about ankle deep",
        lon=-121.8673,
        lat=37.6665,
        minutes_ago=60,
        extraction=SHALLOW_FLOOD,
    ),
    _report(
        "report-4",
        "Power line hanging low over the sidewalk on Oak Ave",
        lon=-121.8813,
        lat=37.6587,
        minutes_ago=45,
        extraction=LINE_DOWN,
    ),
    _report(
        "report-5",
        "Pole leaning with wires down by the Oak Ave bus stop",
        lon=-121.8811,
        lat=37.6589,
        minutes_ago=30,
        extraction=LINE_DOWN,
    ),
)

INCIDENTS = (
    SeedIncident(
        key="incident-1",
        damage_type=DamageType.FALLEN_TREE,
        first_report_key="report-1",
        merges=(SeedMerge("report-2", distance_m=34.0, similarity=0.91, time_gap_s=900),),
        lon=-121.87455,
        lat=37.6625,
        radius_m=40.0,
    ),
    SeedIncident(
        key="incident-2",
        damage_type=DamageType.FLOODING,
        first_report_key="report-3",
        merges=(),
        lon=-121.8673,
        lat=37.6665,
        radius_m=25.0,
    ),
    SeedIncident(
        key="incident-3",
        damage_type=DamageType.DOWNED_LINE,
        first_report_key="report-4",
        merges=(SeedMerge("report-5", distance_m=28.0, similarity=0.88, time_gap_s=900),),
        lon=-121.8812,
        lat=37.6588,
        radius_m=35.0,
    ),
)


def _rows(now: datetime) -> list[tuple[type[Base], list[dict[str, Any]]]]:
    reports: list[dict[str, Any]] = []
    extractions: list[dict[str, Any]] = []
    submitted: dict[str, datetime] = {}
    for r in REPORTS:
        at = now - timedelta(minutes=r.minutes_ago)
        submitted[r.key] = at
        reports.append(
            {
                "id": seed_id(r.key),
                "client_submission_id": f"seed-{r.key}",
                "source": SourceType.SIMULATOR,
                "text": r.text,
                "location": _point(r.lon, r.lat),
                "location_accuracy_m": GPS_ACCURACY_M,
                "location_source": LocationSource.GPS,
                "content_hash": seed_id(f"{r.key}/content").hex,
                "submitted_at": at,
                "received_at": at,
            }
        )
        extractions.append(
            {
                "id": seed_id(f"{r.key}/extraction"),
                "report_id": seed_id(r.key),
                "status": ExtractionStatus.SUCCEEDED,
                "model": SEED_MODEL,
                "prompt_version": SEED_PROMPT_VERSION,
                "damage_type": r.damage_type,
                "severity": r.severity,
                "hazards": r.hazards.model_dump(mode="json"),
                "raw_output": r.output().model_dump(mode="json"),
                "created_at": at,
            }
        )

    incidents: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    for inc in INCIDENTS:
        incident_id = seed_id(inc.key)
        create_id = seed_id(f"{inc.key}/create")
        incidents.append(
            {
                "id": incident_id,
                "status": IncidentStatus.OPEN,
                "damage_type": inc.damage_type,
                "centroid": _point(inc.lon, inc.lat),
                "radius_m": inc.radius_m,
                "report_count": 1 + len(inc.merges),
                # The create and each merge are membership changes, and each one bumps the version.
                "version": 1 + len(inc.merges),
            }
        )
        events.append(
            {
                "id": create_id,
                "incident_id": incident_id,
                "kind": EventKind.CREATE,
                "actor": Actor.SYSTEM,
                # Every row in one multi-row INSERT needs the same keys, so evidence is explicit.
                "evidence": {},
                "created_at": submitted[inc.first_report_key],
            }
        )
        links.append(
            {
                "id": seed_id(f"{inc.key}/{inc.first_report_key}"),
                "report_id": seed_id(inc.first_report_key),
                "incident_id": incident_id,
                "added_by_event_id": create_id,
            }
        )
        for merge in inc.merges:
            merge_id = seed_id(f"{inc.key}/merge/{merge.report_key}")
            events.append(
                {
                    "id": merge_id,
                    "incident_id": incident_id,
                    "kind": EventKind.MERGE,
                    "actor": Actor.SYSTEM,
                    # report_ids is what a real merge writes and what the history line counts.
                    "evidence": {
                        "report_ids": [str(seed_id(merge.report_key))],
                        "distance_m": merge.distance_m,
                        "similarity": merge.similarity,
                        "time_gap_s": merge.time_gap_s,
                    },
                    "created_at": submitted[merge.report_key],
                }
            )
            links.append(
                {
                    "id": seed_id(f"{inc.key}/{merge.report_key}"),
                    "report_id": seed_id(merge.report_key),
                    "incident_id": incident_id,
                    "added_by_event_id": merge_id,
                }
            )

    return [
        (Report, reports),
        (ReportExtraction, extractions),
        (Incident, incidents),
        (IncidentEvent, events),
        (IncidentReport, links),
    ]


def seed(session: Session, settings: Settings | None = None) -> dict[str, int]:
    """Insert any missing seed rows and rank the seeded incidents, in the caller's transaction.
    Returns rows inserted per table."""
    settings = settings or get_settings()
    ranking = DefaultPriorityManager(
        load_rules(settings.priority_rules_path), settings.extraction_min_confidence
    )
    now: datetime = session.scalars(func.now()).one()
    inserted: dict[str, int] = {}
    for model, rows in _rows(now):
        table = Base.metadata.tables[model.__tablename__]
        result = session.execute(
            insert(table)
            .values(rows)
            .on_conflict_do_nothing(index_elements=[table.c.id])
            .returning(table.c.id)
        )
        inserted[table.name] = len(result.all())
    ranking.recalculate(session, [seed_id(inc.key) for inc in INCIDENTS])
    return inserted


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    with get_session_factory()() as session:
        inserted = seed(session)
        session.commit()
    for table, count in inserted.items():
        logger.info("%s: %d inserted", table, count)


if __name__ == "__main__":
    main()
