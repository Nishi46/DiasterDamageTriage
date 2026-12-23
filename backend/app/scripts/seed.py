"""Sample data for UI work: `python -m app.scripts.seed`.

Inserts 5 made-up reports (each with a succeeded extraction) grouped into
3 open incidents, with the `create` and `merge` events and `incident_reports`
links that the merger would have written. Every row has a fixed ID derived
from SEED_NAMESPACE and is inserted with ON CONFLICT DO NOTHING, so running
the script again changes nothing.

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
)
from app.models.incidents import Incident, IncidentEvent, IncidentReport
from app.models.reports import Report, ReportExtraction

logger = logging.getLogger(__name__)

SEED_NAMESPACE = uuid.UUID("5eed0000-0000-4000-8000-000000000000")
SEED_MODEL = "seed"
SEED_PROMPT_VERSION = "seed"
GPS_ACCURACY_M = 8.0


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
    hazards: dict[str, Any]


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
    priority: int
    priority_reasons: tuple[dict[str, Any], ...]


def _report(
    key: str,
    text: str,
    lon: float,
    lat: float,
    minutes_ago: int,
    extraction: tuple[DamageType, Severity, dict[str, Any]],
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


TREE_BLOCKING_ROAD = (DamageType.FALLEN_TREE, Severity.HIGH, {"road_blocked": True})
SHALLOW_FLOOD = (DamageType.FLOODING, Severity.MEDIUM, {"water_depth": "shallow"})
LINE_DOWN = (DamageType.DOWNED_LINE, Severity.HIGH, {"live_wire_risk": True})

REPORTS = (
    _report(
        "report-1",
        "Big oak fell across Maple St, both lanes blocked",
        lon=-122.4194,
        lat=37.7749,
        minutes_ago=95,
        extraction=TREE_BLOCKING_ROAD,
    ),
    _report(
        "report-2",
        "Tree down on Maple near the bakery, cars turning around",
        lon=-122.4191,
        lat=37.7751,
        minutes_ago=80,
        extraction=TREE_BLOCKING_ROAD,
    ),
    _report(
        "report-3",
        "Water over the road at the river underpass, about ankle deep",
        lon=-122.4120,
        lat=37.7790,
        minutes_ago=60,
        extraction=SHALLOW_FLOOD,
    ),
    _report(
        "report-4",
        "Power line hanging low over the sidewalk on Oak Ave",
        lon=-122.4260,
        lat=37.7712,
        minutes_ago=45,
        extraction=LINE_DOWN,
    ),
    _report(
        "report-5",
        "Pole leaning with wires down by the Oak Ave bus stop",
        lon=-122.4258,
        lat=37.7714,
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
        lon=-122.41925,
        lat=37.7750,
        radius_m=40.0,
        priority=70,
        priority_reasons=({"code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 30},),
    ),
    SeedIncident(
        key="incident-2",
        damage_type=DamageType.FLOODING,
        first_report_key="report-3",
        merges=(),
        lon=-122.4120,
        lat=37.7790,
        radius_m=25.0,
        priority=40,
        priority_reasons=({"code": "WATER_ON_ROAD", "label": "Water on the road", "points": 20},),
    ),
    SeedIncident(
        key="incident-3",
        damage_type=DamageType.DOWNED_LINE,
        first_report_key="report-4",
        merges=(SeedMerge("report-5", distance_m=28.0, similarity=0.88, time_gap_s=900),),
        lon=-122.4259,
        lat=37.7713,
        radius_m=35.0,
        priority=85,
        priority_reasons=({"code": "LIVE_WIRE_RISK", "label": "Possible live wire", "points": 40},),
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
                "hazards": r.hazards,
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
                "priority": inc.priority,
                "priority_reasons": list(inc.priority_reasons),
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
                    "evidence": {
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


def seed(session: Session) -> dict[str, int]:
    """Insert any missing seed rows in the caller's transaction. Returns rows inserted per table."""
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
