"""StormRepository: the storm's database checks, scoped to one run's `sim:<run_id>:` prefix."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domain.enums import EventKind, ExtractionErrorCode, JobStatus, SourceType
from app.models.queue_jobs import QueueJob
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.repositories.storm_repository import QueueDepth, StormRepository
from app.storm.types import DuplicateFindings, FailedJob, LostReport
from tests.factories import make_event, make_incident, make_link, make_report

PREFIX = "sim:run_1:"
T0 = datetime(2026, 1, 15, 8, 0, tzinfo=UTC)


def _report(
    session: Session, n: str, *, prefix: str = PREFIX, created_at: datetime = T0, **fields: object
) -> uuid.UUID:
    report = make_report(
        client_submission_id=f"{prefix}{n}",
        source=SourceType.SIMULATOR,
        created_at=created_at,
        **fields,
    )
    session.add(report)
    session.flush()
    return report.id


def _job(
    session: Session,
    report_id: uuid.UUID,
    status: JobStatus = JobStatus.DONE,
    *,
    topic: str = EXTRACT_REPORT_TOPIC,
    last_error: str | None = None,
    locked_by: str | None = None,
) -> None:
    session.add(
        QueueJob(
            topic=topic,
            payload={"report_id": str(report_id)},
            dedupe_key=str(report_id),
            status=status,
            max_attempts=5,
            last_error=last_error,
            locked_by=locked_by,
        )
    )
    session.flush()


def _placed(
    session: Session,
    report_id: uuid.UUID,
    *,
    kind: EventKind = EventKind.CREATE,
    linked_at: datetime = T0,
) -> uuid.UUID:
    """Place a report the way the merge manager does: a placement event, then a link."""
    incident = make_incident()
    session.add(incident)
    session.flush()
    event = make_event(incident.id, kind=kind, evidence={"report_id": str(report_id)})
    session.add(event)
    session.flush()
    session.add(
        make_link(
            report_id=report_id,
            incident_id=incident.id,
            added_by_event_id=event.id,
            created_at=linked_at,
        )
    )
    session.flush()
    return incident.id


def _clean(session: Session, n: str) -> uuid.UUID:
    report_id = _report(session, n)
    _job(session, report_id)
    _placed(session, report_id)
    return report_id


def test_a_clean_run_has_no_findings(session: Session) -> None:
    ids = {_clean(session, "1"), _clean(session, "2")}

    results = StormRepository(session).results(PREFIX)

    assert results.stored_report_ids == frozenset(ids)
    assert results.lost == ()
    assert results.duplicates == DuplicateFindings()
    assert results.duplicates.empty
    assert results.failed == ()


def test_a_report_with_no_job_is_lost(session: Session) -> None:
    report_id = _report(session, "1")
    _placed(session, report_id)

    assert StormRepository(session).lost(PREFIX) == [
        LostReport(
            report_id=report_id,
            client_submission_id=f"{PREFIX}1",
            done_jobs=0,
            active_links=1,
            job_statuses=(),
        )
    ]


def test_a_report_whose_job_is_still_pending_is_lost(session: Session) -> None:
    report_id = _report(session, "1")
    _job(session, report_id, JobStatus.PENDING)

    [lost] = StormRepository(session).lost(PREFIX)

    assert lost.report_id == report_id
    assert lost.job_statuses == (JobStatus.PENDING.value,)
    assert (lost.done_jobs, lost.active_links) == (0, 0)


def test_a_done_report_without_an_active_link_is_lost(session: Session) -> None:
    report_id = _report(session, "1")
    _job(session, report_id)

    [lost] = StormRepository(session).lost(PREFIX)

    assert (lost.report_id, lost.done_jobs, lost.active_links) == (report_id, 1, 0)


def test_a_cache_miss_is_listed_by_its_content_hash(session: Session) -> None:
    report_id = _report(session, "1", content_hash="ab" * 32)
    error = f"{ExtractionErrorCode.REPLAY_CACHE_MISS}: no cached extraction"
    _job(session, report_id, JobStatus.FAILED, last_error=error)
    _clean(session, "2")

    assert StormRepository(session).failed(PREFIX) == [
        FailedJob(report_id=report_id, content_hash="ab" * 32, error=error)
    ]


def test_two_placement_events_for_one_report_are_a_duplicate(session: Session) -> None:
    report_id = _clean(session, "1")
    # A second placement event naming the same report (its link is gone, so the unique
    # active-link index holds; the event alone is the duplicate).
    incident = make_incident()
    session.add(incident)
    session.flush()
    session.add(
        make_event(incident.id, kind=EventKind.MERGE, evidence={"report_id": str(report_id)})
    )
    session.flush()

    duplicates = StormRepository(session).duplicates(PREFIX)

    assert duplicates.reports_with_many_placements == (report_id,)
    assert duplicates.dedupe_keys_with_many_jobs == ()
    assert duplicates.reports_with_many_links == ()


def test_an_absorbed_incidents_moved_reports_are_not_duplicates(session: Session) -> None:
    moved = _clean(session, "1")
    bridging = _clean(session, "2")
    absorbed, survivor = make_incident(), make_incident()
    session.add_all([absorbed, survivor])
    session.flush()
    evidence = {
        "report_ids": [str(moved)],
        "moved_report_ids": [str(moved)],
        "bridging_report_id": str(bridging),
        "absorbed_incident_id": str(absorbed.id),
        "survivor_incident_id": str(survivor.id),
    }
    session.add_all(
        [
            make_event(survivor.id, kind=EventKind.MERGE, evidence=evidence),
            make_event(absorbed.id, kind=EventKind.MERGE, evidence=evidence),
        ]
    )
    session.flush()

    assert StormRepository(session).duplicates(PREFIX).empty


def _drop_index(session: Session, name: str) -> None:
    """Drop a unique index inside the test's own transaction, which the session fixture
    rolls back on close, so the next test sees the full schema again."""
    session.execute(text(f"DROP INDEX {name}"))


def test_a_dedupe_key_with_two_extraction_jobs_is_a_duplicate(session: Session) -> None:
    report_id = _clean(session, "1")
    # The (topic, dedupe_key) index forbids this today; the check must still catch it.
    _drop_index(session, "idx_queue_jobs_topic_dedupe_key_unique")
    _job(session, report_id)

    duplicates = StormRepository(session).duplicates(PREFIX)

    assert duplicates.dedupe_keys_with_many_jobs == (str(report_id),)


def test_a_job_under_another_topic_is_not_a_duplicate(session: Session) -> None:
    report_id = _clean(session, "1")
    _job(session, report_id, topic="other.topic")

    assert StormRepository(session).duplicates(PREFIX).empty


def test_a_soft_deleted_link_beside_an_active_one_is_neither_duplicate_nor_lost(
    session: Session,
) -> None:
    report_id = _clean(session, "1")
    # An earlier placement that a split or undo removed (soft-deleted, never overwritten).
    session.add(
        make_link(
            report_id=report_id,
            removed_by_event_id=uuid.uuid4(),
            deleted_at=T0 + timedelta(minutes=1),
        )
    )
    session.flush()

    repo = StormRepository(session)

    assert repo.duplicates(PREFIX).reports_with_many_links == ()
    assert repo.lost(PREFIX) == []


def test_two_active_links_for_one_report_are_a_duplicate(session: Session) -> None:
    report_id = _clean(session, "1")
    # The partial unique index forbids this today; the check must still catch it.
    _drop_index(session, "idx_incident_reports_report_id_unique")
    session.add(make_link(report_id=report_id))
    session.flush()

    repo = StormRepository(session)

    assert repo.duplicates(PREFIX).reports_with_many_links == (report_id,)
    [lost] = repo.lost(PREFIX)
    assert (lost.report_id, lost.active_links) == (report_id, 2)


def test_another_runs_reports_are_ignored(session: Session) -> None:
    mine = _clean(session, "1")
    # Another run, and a prefix that only matches if `_` is read as a LIKE wildcard.
    for prefix in ("sim:run_2:", "sim:runX1:"):
        other = _report(session, "1", prefix=prefix)
        _job(session, other, JobStatus.FAILED, last_error="REPLAY_CACHE_MISS: x")
        _placed(session, other)
        session.add(make_event(uuid.uuid4(), evidence={"report_id": str(other)}))
    _report(session, "lost", prefix="sim:run_2:")
    session.flush()

    repo = StormRepository(session)
    results = repo.results(PREFIX)

    assert results.stored_report_ids == frozenset({mine})
    assert results.lost == ()
    assert results.duplicates.empty
    assert results.failed == ()
    assert repo.latencies(PREFIX) == [0.0]
    assert repo.queue_depth(PREFIX) == QueueDepth(pending=0, processing=0)


def test_latency_runs_from_report_creation_to_its_first_link(session: Session) -> None:
    fast = _report(session, "1", created_at=T0)
    _job(session, fast)
    _placed(session, fast, linked_at=T0 + timedelta(seconds=2))
    slow = _report(session, "2", created_at=T0)
    _job(session, slow)
    _placed(session, slow, linked_at=T0 + timedelta(seconds=7.5))
    _report(session, "unplaced")

    assert sorted(StormRepository(session).latencies(PREFIX)) == [2.0, 7.5]


def test_queue_depth_counts_this_runs_pending_and_processing_jobs(session: Session) -> None:
    for n, status in enumerate(
        [JobStatus.PENDING, JobStatus.PENDING, JobStatus.PROCESSING, JobStatus.DONE]
    ):
        _job(session, _report(session, str(n)), status)
    _job(session, _report(session, "x", prefix="sim:other:"), JobStatus.PENDING)

    depth = StormRepository(session).queue_depth(PREFIX)

    assert depth == QueueDepth(pending=2, processing=1)
    assert depth.total == 3


def test_jobs_held_counts_one_workers_processing_jobs(session: Session) -> None:
    for n, (status, holder) in enumerate(
        [
            (JobStatus.PROCESSING, "storm-worker-1-0"),
            (JobStatus.PROCESSING, "storm-worker-1-0"),
            (JobStatus.PROCESSING, "storm-worker-2-0"),
            (JobStatus.DONE, "storm-worker-1-0"),
        ]
    ):
        _job(session, _report(session, str(n)), status, locked_by=holder)
    other = _report(session, "x", prefix="sim:other:")
    _job(session, other, JobStatus.PROCESSING, locked_by="storm-worker-1-0")

    repo = StormRepository(session)

    assert repo.jobs_held(PREFIX, "storm-worker-1-0") == 2
    assert repo.jobs_held(PREFIX, "storm-worker-3-0") == 0
