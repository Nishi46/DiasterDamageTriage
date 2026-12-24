"""EvalRepository: the final state an eval run measures, read straight from the database."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.domain.enums import (
    DamageType,
    EventKind,
    ExtractionStatus,
    IncidentStatus,
    JobStatus,
    SourceType,
)
from app.models.queue_jobs import QueueJob
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.repositories.eval_repository import EvalRepository, ReportState
from tests.factories import (
    default_raw_output,
    make_event,
    make_extraction,
    make_incident,
    make_link,
    make_report,
)
from tests.merge.helpers import TOWN, ewkt, metres_east

PREFIX = "eval:run1:"
T0 = datetime(2026, 1, 15, 8, 0, tzinfo=UTC)


def _report(session: Session, eval_id: str, *, prefix: str = PREFIX, **fields: object) -> uuid.UUID:
    report = make_report(
        client_submission_id=f"{prefix}{eval_id}",
        source=SourceType.EVAL,
        **{"received_at": T0, **fields},
    )
    session.add(report)
    session.flush()
    return report.id


def _incident(session: Session, **fields: object) -> uuid.UUID:
    incident = make_incident(**fields)
    session.add(incident)
    session.flush()
    return incident.id


def _link(
    session: Session, report_id: uuid.UUID, incident_id: uuid.UUID, *, active: bool = True
) -> None:
    event = make_event(incident_id)
    session.add(event)
    session.flush()
    link = make_link(report_id=report_id, incident_id=incident_id, added_by_event_id=event.id)
    if not active:
        removal = make_event(incident_id, kind=EventKind.SPLIT)
        session.add(removal)
        session.flush()
        link.removed_by_event_id = removal.id
        link.deleted_at = datetime.now(UTC)
    session.add(link)
    session.flush()


def _job(session: Session, report_id: uuid.UUID, status: JobStatus) -> None:
    session.add(
        QueueJob(
            topic=EXTRACT_REPORT_TOPIC,
            payload={"report_id": str(report_id)},
            dedupe_key=str(report_id),
            status=status,
            max_attempts=5,
        )
    )
    session.flush()


def _states(session: Session) -> dict[str, ReportState]:
    states = EvalRepository(session).report_states(SourceType.EVAL, PREFIX)
    return {s.client_submission_id.removeprefix(PREFIX): s for s in states}


def test_report_states_follow_only_the_active_link(session: Session) -> None:
    report = _report(session, "r001")
    old, current = _incident(session), _incident(session)
    _link(session, report, old, active=False)
    _link(session, report, current)

    (state,) = EvalRepository(session).report_states(SourceType.EVAL, PREFIX)

    assert state.report_id == report
    assert state.incident_id == current
    assert state.received_at == T0


def test_an_absorbed_incident_maps_to_its_survivor(session: Session) -> None:
    report = _report(session, "r001")
    survivor = _incident(session)
    middle = _incident(session, status=IncidentStatus.MERGED, merged_into_id=survivor)
    absorbed = _incident(session, status=IncidentStatus.MERGED, merged_into_id=middle)
    _link(session, report, absorbed)

    (state,) = EvalRepository(session).report_states(SourceType.EVAL, PREFIX)

    assert state.incident_id == survivor


def test_an_unplaced_report_has_no_incident(session: Session) -> None:
    _report(session, "r001")
    (state,) = EvalRepository(session).report_states(SourceType.EVAL, PREFIX)
    assert state.incident_id is None
    assert state.extraction is None


def test_only_this_runs_reports_are_read(session: Session) -> None:
    _report(session, "r001")
    _report(session, "r002", prefix="eval:run2:")
    # An underscore is a LIKE wildcard; it must match only itself.
    _report(session, "x", prefix="eval_run1:")
    session.add(make_report(client_submission_id=f"{PREFIX}r003", source=SourceType.SIMULATOR))
    session.flush()

    assert set(_states(session)) == {"r001"}


def test_the_newest_succeeded_extraction_is_current(session: Session) -> None:
    report = _report(session, "r001")
    session.add_all(
        [
            make_extraction(
                report,
                damage_type="flooding",
                raw_output=default_raw_output(damage_type="flooding", confidence=0.5),
                # One succeeded row per prompt version: an older prompt's answer.
                prompt_version="v0",
                created_at=T0,
            ),
            make_extraction(
                report,
                damage_type="road_damage",
                raw_output=default_raw_output(damage_type="road_damage", confidence=0.65),
                created_at=T0 + timedelta(minutes=1),
            ),
            make_extraction(
                report,
                status=ExtractionStatus.FAILED,
                damage_type=None,
                severity=None,
                hazards={},
                embedding=None,
                embedding_model=None,
                error="INVALID_OUTPUT: bad json",
                created_at=T0 + timedelta(minutes=2),
            ),
        ]
    )
    session.flush()

    (state,) = EvalRepository(session).report_states(SourceType.EVAL, PREFIX)

    assert state.extraction is not None
    assert state.extraction.damage_type is DamageType.ROAD_DAMAGE
    assert state.extraction.confidence == 0.65


def test_deferred_failed_rows_not_counted(session: Session) -> None:
    report = _report(session, "r001")
    clean = _report(session, "r002")

    def failed(error: str) -> object:
        return make_extraction(
            report,
            status=ExtractionStatus.FAILED,
            damage_type=None,
            severity=None,
            hazards={},
            embedding=None,
            embedding_model=None,
            error=error,
        )

    session.add_all(
        [failed("DEFERRED: daily_budget"), failed("INVALID_OUTPUT: x"), failed("EMBEDDING_FAILED")]
    )
    session.flush()

    attempts = EvalRepository(session).failed_attempts(SourceType.EVAL, PREFIX)

    assert attempts == {report: 2}
    assert clean not in attempts


def test_open_rank_keys_skip_closed_merged_and_deleted_incidents(session: Session) -> None:
    open_id = _incident(session, priority=70)
    survivor = _incident(session, priority=None)
    _incident(session, status=IncidentStatus.CLOSED, priority=90)
    _incident(session, status=IncidentStatus.MERGED, merged_into_id=survivor, priority=80)
    _incident(session, priority=60, deleted_at=datetime.now(UTC))
    report = _report(session, "r001", received_at=T0 + timedelta(hours=1))
    _link(session, report, open_id)

    keys = {k.incident_id: k for k in EvalRepository(session).open_rank_keys()}

    assert set(keys) == {open_id, survivor}
    assert keys[open_id].priority == 70
    assert keys[open_id].oldest_received_at == T0 + timedelta(hours=1)


def test_report_counts_count_active_links_to_live_reports(session: Session) -> None:
    single, pair, empty = _incident(session), _incident(session), _incident(session)
    _link(session, _report(session, "r001"), single)
    _link(session, _report(session, "r002"), single, active=False)
    _link(session, _report(session, "r003"), pair)
    _link(session, _report(session, "r004"), pair)
    _link(session, _report(session, "r005", deleted_at=datetime.now(UTC)), pair)

    counts = EvalRepository(session).report_counts([single, pair, empty])

    assert counts == {single: 1, pair: 2, empty: 0}


def test_centroid_distance_is_measured_on_the_geography(session: Session) -> None:
    incident = _incident(session, centroid=ewkt(metres_east(TOWN, 40)))
    no_centroid = _incident(session, centroid=None)

    distances = EvalRepository(session).centroid_distances(
        {incident: TOWN, no_centroid: TOWN, uuid.uuid4(): TOWN}
    )

    assert abs((distances[incident] or 0) - 40) <= 0.5
    assert distances[no_centroid] is None
    assert len(distances) == 2


def test_job_counts_cover_this_runs_reports_only(session: Session) -> None:
    _job(session, _report(session, "r001"), JobStatus.DONE)
    _job(session, _report(session, "r002"), JobStatus.DONE)
    _job(session, _report(session, "r003"), JobStatus.FAILED)
    _job(session, _report(session, "r004", prefix="eval:other:"), JobStatus.PENDING)

    counts = EvalRepository(session).job_counts(PREFIX)

    assert counts[JobStatus.DONE] == 2
    assert counts[JobStatus.FAILED] == 1
    assert counts[JobStatus.PENDING] == 0
    assert counts[JobStatus.PROCESSING] == 0
