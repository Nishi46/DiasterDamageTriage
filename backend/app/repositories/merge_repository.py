"""Candidate reads for the merge engine (Feature 5). Read only; never commits.

Locations come only from the `report_effective_locations` view (contracts R4), times only
from `reports.received_at` (R3), and a member's embedding from its current extraction (R13).
"""

import logging
import uuid
from collections.abc import Collection
from datetime import timedelta
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    Float,
    Select,
    and_,
    case,
    cast,
    exists,
    false,
    func,
    or_,
    select,
    true,
)
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session, aliased

from app.domain.enums import EventKind, ExtractionStatus, IncidentStatus
from app.domain.geo import LonLat
from app.domain.merge import (
    CandidateIncident,
    MemberMatch,
    MergeThresholds,
    PlacementInput,
    StoredEvent,
)
from app.models.incidents import Incident, IncidentEvent, IncidentReport, MergeBlock
from app.models.reports import Report, ReportExtraction
from app.repositories.shared_sql import (
    CURRENT_EXTRACTION_ORDER,
    effective_locations,
    geography_point,
)

logger = logging.getLogger(__name__)


def _block_between(first: Any, second: Any) -> Any:
    """An active block for the pair, whichever way round it is stored."""
    return exists().where(
        MergeBlock.deleted_at.is_(None),
        or_(
            and_(MergeBlock.report_a_id == first, MergeBlock.report_b_id == second),
            and_(MergeBlock.report_a_id == second, MergeBlock.report_b_id == first),
        ),
    )


class MergeRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def placement_input(
        self, report_id: uuid.UUID, extraction_id: uuid.UUID | None
    ) -> PlacementInput | None:
        """None when the report doesn't exist. A soft-deleted report has no location.
        Raises LookupError when `extraction_id` isn't a succeeded extraction."""
        as_geometry = cast(effective_locations.c.location, Geometry)
        report = self._session.execute(
            select(
                Report.received_at,
                func.ST_X(as_geometry).label("lon"),
                func.ST_Y(as_geometry).label("lat"),
                effective_locations.c.accuracy_m,
            )
            .select_from(Report)
            .outerjoin(
                effective_locations,
                and_(
                    effective_locations.c.report_id == Report.id,
                    effective_locations.c.location.is_not(None),
                ),
            )
            .where(Report.id == report_id)
        ).one_or_none()
        if report is None:
            return None
        extraction = None
        if extraction_id is not None:
            extraction = self._session.execute(
                select(
                    ReportExtraction.damage_type,
                    ReportExtraction.raw_output["confidence"].as_float().label("confidence"),
                    ReportExtraction.embedding_model,
                    ReportExtraction.embedding.is_not(None).label("has_embedding"),
                ).where(
                    ReportExtraction.id == extraction_id,
                    ReportExtraction.report_id == report_id,
                    ReportExtraction.status == ExtractionStatus.SUCCEEDED.value,
                )
            ).one_or_none()
            if extraction is None:
                raise LookupError(f"No succeeded extraction {extraction_id} for {report_id}")
        return PlacementInput(
            report_id=report_id,
            extraction_id=extraction_id,
            location=None if report.lon is None else LonLat(lon=report.lon, lat=report.lat),
            accuracy_m=None if report.lon is None else report.accuracy_m,
            received_at=report.received_at,
            damage_type=None if extraction is None else extraction.damage_type,
            confidence=None if extraction is None else extraction.confidence,
            embedding_model=None if extraction is None else extraction.embedding_model,
            has_embedding=extraction is not None and extraction.has_embedding,
        )

    def nearby_members(
        self, report: PlacementInput, thresholds: MergeThresholds
    ) -> list[MemberMatch]:
        """Active members of open incidents, of any type, within the distance and received
        within the time window of the report (R3). Nearest first, at most `max_candidates`."""
        rows = self._session.execute(self.nearby_statement(report, thresholds)).all()
        if len(rows) >= thresholds.max_candidates:
            # The cap applies before the type and similarity checks, so nearer members of
            # other types could crowd out a match; raise MERGE_MAX_CANDIDATES if this shows.
            logger.warning(
                "Candidate search for report %s hit MERGE_MAX_CANDIDATES (%d)",
                report.report_id,
                thresholds.max_candidates,
            )
        return [_match(row) for row in rows]

    @staticmethod
    def nearby_statement(
        report: PlacementInput, thresholds: MergeThresholds
    ) -> Select[*tuple[Any, ...]]:
        """The candidate search as a statement, so a test can `EXPLAIN` it."""
        point = geography_point(MergeRepository._located(report))
        window = timedelta(seconds=thresholds.time_window_s)
        distance = func.ST_Distance(effective_locations.c.location, point)
        return (
            MergeRepository._members(report)
            .where(
                func.ST_DWithin(effective_locations.c.location, point, thresholds.max_distance_m),
                Report.received_at.between(
                    report.received_at - window, report.received_at + window
                ),
            )
            # The report ID breaks distance ties, so the same rows win every time.
            .order_by(distance, IncidentReport.report_id)
            .limit(thresholds.max_candidates)
        )

    def nearest_member(self, report: PlacementInput) -> MemberMatch | None:
        """The closest active member of any open incident, however far (a KNN lookup)."""
        point = geography_point(self._located(report))
        row = self._session.execute(
            self._members(report).order_by(effective_locations.c.location.op("<->")(point)).limit(1)
        ).one_or_none()
        return None if row is None else _match(row)

    def incidents_blocked_with(
        self, report_id: uuid.UUID, incident_ids: Collection[uuid.UUID]
    ) -> set[uuid.UUID]:
        """The incidents with any active member blocked with the report."""
        if not incident_ids:
            return set()
        found = self._session.scalars(
            select(IncidentReport.incident_id)
            .distinct()
            .where(
                IncidentReport.deleted_at.is_(None),
                IncidentReport.incident_id.in_(incident_ids),
                _block_between(IncidentReport.report_id, report_id),
            )
        )
        return set(found)

    def blocked_incident_pairs(
        self, incident_ids: Collection[uuid.UUID]
    ) -> set[frozenset[uuid.UUID]]:
        """Pairs of these incidents with a block between any of their active members."""
        if len(incident_ids) < 2:
            return set()
        first, second = aliased(IncidentReport), aliased(IncidentReport)
        rows = self._session.execute(
            select(first.incident_id, second.incident_id)
            .distinct()
            .join(second, first.incident_id < second.incident_id)
            .where(
                first.deleted_at.is_(None),
                second.deleted_at.is_(None),
                first.incident_id.in_(incident_ids),
                second.incident_id.in_(incident_ids),
                _block_between(first.report_id, second.report_id),
            )
        ).all()
        return {frozenset(row) for row in rows}

    def candidate_incidents(
        self, incident_ids: Collection[uuid.UUID]
    ) -> dict[uuid.UUID, CandidateIncident]:
        if not incident_ids:
            return {}
        rows = self._session.execute(
            select(
                IncidentReport.incident_id,
                func.count().label("active_count"),
                func.min(Report.received_at).label("oldest"),
            )
            .join(Report, Report.id == IncidentReport.report_id)
            .where(
                IncidentReport.deleted_at.is_(None),
                IncidentReport.incident_id.in_(incident_ids),
            )
            .group_by(IncidentReport.incident_id)
        ).all()
        return {
            row.incident_id: CandidateIncident(
                incident_id=row.incident_id,
                active_count=row.active_count,
                oldest_received_at=row.oldest,
            )
            for row in rows
        }

    def merge_event(self, event_id: uuid.UUID) -> StoredEvent | None:
        """Any event by ID (`undo` decides whether it can be undone)."""
        row = self._session.execute(
            select(
                IncidentEvent.id,
                IncidentEvent.incident_id,
                IncidentEvent.kind,
                IncidentEvent.evidence,
            ).where(IncidentEvent.id == event_id)
        ).one_or_none()
        if row is None:
            return None
        return StoredEvent(
            id=row.id, incident_id=row.incident_id, kind=EventKind(row.kind), evidence=row.evidence
        )

    def is_undone(self, event_id: uuid.UUID) -> bool:
        undone: bool = self._session.execute(
            select(exists().where(IncidentEvent.reverses_event_id == event_id))
        ).scalar_one()
        return undone

    @staticmethod
    def _located(report: PlacementInput) -> LonLat:
        if report.location is None or report.extraction_id is None or not report.has_embedding:
            raise ValueError("Only a located report with an embedding has merge candidates")
        return report.location

    @staticmethod
    def _members(report: PlacementInput) -> Select[*tuple[Any, ...]]:
        point = geography_point(MergeRepository._located(report))
        mine = aliased(ReportExtraction)
        current = (
            select(ReportExtraction.embedding, ReportExtraction.embedding_model)
            .where(
                ReportExtraction.report_id == IncidentReport.report_id,
                ReportExtraction.status == ExtractionStatus.SUCCEEDED.value,
            )
            .order_by(*CURRENT_EXTRACTION_ORDER)
            .limit(1)
            .lateral("current")
        )
        same_model = func.coalesce(current.c.embedding_model == mine.embedding_model, false())
        return (
            select(
                IncidentReport.incident_id,
                IncidentReport.report_id,
                func.ST_Distance(effective_locations.c.location, point).label("distance_m"),
                cast(
                    func.abs(func.extract("epoch", Report.received_at - report.received_at)),
                    Float,
                ).label("time_gap_s"),
                func.coalesce(Incident.damage_type == report.damage_type, false()).label(
                    "same_type"
                ),
                same_model.label("same_model"),
                case(
                    (same_model, 1 - current.c.embedding.cosine_distance(mine.embedding)),
                    else_=None,
                ).label("similarity"),
                _block_between(IncidentReport.report_id, report.report_id).label("pair_blocked"),
            )
            .select_from(IncidentReport)
            .join(
                Incident,
                and_(
                    Incident.id == IncidentReport.incident_id,
                    Incident.status == IncidentStatus.OPEN.value,
                    Incident.deleted_at.is_(None),
                ),
            )
            .join(
                effective_locations,
                and_(
                    effective_locations.c.report_id == IncidentReport.report_id,
                    effective_locations.c.location.is_not(None),
                ),
            )
            .join(Report, Report.id == IncidentReport.report_id)
            .outerjoin(current, true())
            .join(mine, mine.id == report.extraction_id)
            .where(
                IncidentReport.deleted_at.is_(None),
                IncidentReport.report_id != report.report_id,
            )
        )


def _match(row: Row[Any]) -> MemberMatch:
    return MemberMatch(
        incident_id=row.incident_id,
        report_id=row.report_id,
        distance_m=float(row.distance_m),
        time_gap_s=float(row.time_gap_s),
        same_type=bool(row.same_type),
        same_model=bool(row.same_model),
        similarity=None if row.similarity is None else float(row.similarity),
        pair_blocked=bool(row.pair_blocked),
    )
