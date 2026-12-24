import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.domain.enums import DamageType, ExtractionStatus, IncidentStatus
from app.models.reports import Report
from app.repositories.priority_repository import PriorityRepository, StoredPriority
from tests.factories import ReportSpec, default_raw_output, make_extraction, seed_incident

T0 = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)


def test_open_incidents_reads_the_stored_priority(session: Session) -> None:
    reasons = [{"code": "TYPE_FLOODING", "label": "Flooding", "points": 15}]
    incident = seed_incident(session, damage_type=DamageType.FLOODING, priority=15, reasons=reasons)

    stored = PriorityRepository(session).open_incidents([incident.id])

    assert stored == {
        incident.id: StoredPriority(damage_type=DamageType.FLOODING, priority=15, reasons=reasons)
    }


def test_merged_closed_and_deleted_incidents_are_absent(session: Session) -> None:
    merged = seed_incident(session, status=IncidentStatus.MERGED)
    closed = seed_incident(session, status=IncidentStatus.CLOSED)
    deleted = seed_incident(session, deleted_at=T0)
    unclassified = seed_incident(session, damage_type=None)

    stored = PriorityRepository(session).open_incidents(
        [merged.id, closed.id, deleted.id, unclassified.id]
    )

    assert list(stored) == [unclassified.id]
    assert stored[unclassified.id].damage_type is None


def test_member_facts_excludes_removed_links_and_deleted_reports(session: Session) -> None:
    incident = seed_incident(
        session, reports=[ReportSpec(), ReportSpec(active=False), ReportSpec()]
    )
    repo = PriorityRepository(session)
    members = repo.member_facts([incident.id])[incident.id]
    assert len(members) == 2

    session.execute(update(Report).where(Report.id == members[0].report_id).values(deleted_at=T0))

    remaining = repo.member_facts([incident.id])[incident.id]
    assert [m.report_id for m in remaining] == [members[1].report_id]


def test_member_facts_picks_the_newest_succeeded_extraction(session: Session) -> None:
    incident = seed_incident(
        session,
        reports=[
            ReportSpec(
                extraction_raw_output=default_raw_output(severity="low"),
                extraction_created_at=T0,
            )
        ],
    )
    repo = PriorityRepository(session)
    (only,) = repo.member_facts([incident.id])[incident.id]
    newer = make_extraction(
        only.report_id,
        prompt_version="v2",
        raw_output=default_raw_output(severity="medium"),
        created_at=T0 + timedelta(minutes=1),
    )
    newest_failed = make_extraction(
        only.report_id,
        status=ExtractionStatus.FAILED,
        prompt_version="v3",
        raw_output=None,
        embedding=None,
        embedding_model=None,
        error="INVALID_OUTPUT",
        created_at=T0 + timedelta(minutes=2),
    )
    session.add_all([newer, newest_failed])
    session.flush()

    (member,) = repo.member_facts([incident.id])[incident.id]

    assert member.output is not None
    assert member.output.severity == "medium"


def test_shared_timestamp_goes_to_the_highest_id(session: Session) -> None:
    incident = seed_incident(session, reports=[ReportSpec(extraction_status=None)])
    repo = PriorityRepository(session)
    (only,) = repo.member_facts([incident.id])[incident.id]
    low_id, high_id = sorted([uuid.uuid4(), uuid.uuid4()])
    session.add_all(
        [
            make_extraction(
                only.report_id,
                id=high_id,
                prompt_version="a",
                raw_output=default_raw_output(severity="high"),
                created_at=T0,
            ),
            make_extraction(
                only.report_id,
                id=low_id,
                prompt_version="b",
                raw_output=default_raw_output(severity="low"),
                created_at=T0,
            ),
        ]
    )
    session.flush()

    (member,) = repo.member_facts([incident.id])[incident.id]

    assert member.output is not None
    assert member.output.severity == "high"


def test_only_failed_or_no_extraction_gives_no_output(session: Session) -> None:
    incident = seed_incident(
        session,
        reports=[
            ReportSpec(extraction_status=ExtractionStatus.FAILED),
            ReportSpec(extraction_status=None),
        ],
    )

    members = PriorityRepository(session).member_facts([incident.id])[incident.id]

    assert [m.output for m in members] == [None, None]


def test_member_facts_groups_two_incidents_and_keeps_empty_ones(session: Session) -> None:
    one = seed_incident(session, reports=[ReportSpec()])
    two = seed_incident(session, reports=[ReportSpec(), ReportSpec()])
    empty = seed_incident(session, reports=[])

    members = PriorityRepository(session).member_facts([one.id, two.id, empty.id])

    assert {k: len(v) for k, v in members.items()} == {one.id: 1, two.id: 2, empty.id: 0}


def test_lock_open_skips_closed_and_returns_ascending(session: Session) -> None:
    incidents = [seed_incident(session) for _ in range(3)]
    closed = seed_incident(session, status=IncidentStatus.CLOSED)
    ids = [i.id for i in incidents]

    locked = PriorityRepository(session).lock_open([*reversed(ids), closed.id])

    assert locked == sorted(ids)


def test_open_incident_ids_after_pages_by_id(session: Session) -> None:
    ids = sorted(seed_incident(session).id for _ in range(5))
    seed_incident(session, status=IncidentStatus.MERGED)
    repo = PriorityRepository(session)

    first = repo.open_incident_ids_after(None, 2)
    second = repo.open_incident_ids_after(first[-1], 2)
    third = repo.open_incident_ids_after(second[-1], 2)

    assert first + second + third == ids
    assert repo.open_incident_ids_after(ids[-1], 2) == []


def test_rank_keys_use_the_oldest_active_report(session: Session) -> None:
    incident = seed_incident(
        session,
        priority=40,
        reports=[
            ReportSpec(received_at=T0 - timedelta(hours=1), active=False),
            ReportSpec(received_at=T0 + timedelta(minutes=5)),
            ReportSpec(received_at=T0),
        ],
    )
    empty = seed_incident(session, reports=[])

    keys = {
        k.incident_id: k for k in PriorityRepository(session).rank_keys([incident.id, empty.id])
    }

    assert keys[incident.id].priority == 40
    assert keys[incident.id].oldest_received_at == T0
    assert keys[empty.id].oldest_received_at is None
