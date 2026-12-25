import time
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.enums import EventKind, IncidentStatus
from app.models.incidents import Incident, IncidentEvent
from tests.factories import make_event, make_incident, make_link, make_merge_block, ordered_pair


def _insert(session: Session, row: object) -> None:
    session.add(row)
    session.flush()


def test_incident_gets_defaults(session: Session) -> None:
    incident = make_incident()
    _insert(session, incident)
    session.refresh(incident)

    assert incident.version == 1
    assert incident.report_count == 0
    assert incident.priority_reasons == []
    assert incident.created_at is not None
    assert incident.updated_at is not None
    assert incident.deleted_at is None
    assert incident.closed_reason is None


def test_updated_at_trigger_fires_on_update(session: Session) -> None:
    incident = make_incident()
    _insert(session, incident)
    session.commit()
    session.refresh(incident)
    before = incident.updated_at

    time.sleep(0.01)
    incident.priority = 40
    session.commit()
    session.refresh(incident)

    assert incident.updated_at > before


def test_merged_into_id_without_merged_status_is_rejected(session: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_incidents_merged_into"):
        _insert(session, make_incident(status=IncidentStatus.OPEN, merged_into_id=uuid.uuid4()))


def test_merged_status_without_merged_into_id_is_rejected(session: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_incidents_merged_into"):
        _insert(session, make_incident(status=IncidentStatus.MERGED, merged_into_id=None))


def test_merged_incident_with_target_is_accepted(session: Session) -> None:
    _insert(session, make_incident(status=IncidentStatus.MERGED, merged_into_id=uuid.uuid4()))


@pytest.mark.parametrize(
    ("column", "value", "constraint"),
    [
        ("status", "archived", "ck_incidents_status"),
        ("damage_type", "earthquake", "ck_incidents_damage_type"),
    ],
)
def test_bad_incident_enum_values_are_rejected(
    session: Session, column: str, value: str, constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        _insert(session, make_incident(**{column: value}))


@pytest.mark.parametrize("kind", list(EventKind))
def test_every_event_kind_is_accepted(session: Session, kind: EventKind) -> None:
    _insert(session, make_event(uuid.uuid4(), kind=kind))


@pytest.mark.parametrize(
    ("column", "value", "constraint"),
    [
        ("kind", "teleport", "ck_incident_events_kind"),
        ("actor", "robot", "ck_incident_events_actor"),
    ],
)
def test_bad_event_values_are_rejected(
    session: Session, column: str, value: str, constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        _insert(session, make_event(uuid.uuid4(), **{column: value}))


def test_event_evidence_defaults_to_empty_object(session: Session) -> None:
    event = IncidentEvent(incident_id=uuid.uuid4(), kind=EventKind.CREATE, actor="system")
    _insert(session, event)
    session.expire_all()

    assert session.scalars(select(IncidentEvent.evidence)).one() == {}


def test_second_active_link_for_a_report_is_rejected(session: Session) -> None:
    report_id = uuid.uuid4()
    _insert(session, make_link(report_id=report_id))

    with pytest.raises(IntegrityError, match="idx_incident_reports_report_id_unique"):
        _insert(session, make_link(report_id=report_id))


def test_report_can_be_linked_again_after_soft_delete(session: Session) -> None:
    report_id = uuid.uuid4()
    first = make_link(report_id=report_id)
    _insert(session, first)
    first.deleted_at = datetime.now(UTC)
    first.removed_by_event_id = uuid.uuid4()
    session.flush()

    _insert(session, make_link(report_id=report_id))


def test_out_of_order_merge_block_is_rejected(session: Session) -> None:
    low, high = ordered_pair()

    with pytest.raises(IntegrityError, match="ck_merge_blocks_ordered_pair"):
        _insert(session, make_merge_block(report_a_id=high, report_b_id=low))


def test_merge_block_with_same_report_twice_is_rejected(session: Session) -> None:
    report_id = uuid.uuid4()

    with pytest.raises(IntegrityError, match="ck_merge_blocks_ordered_pair"):
        _insert(session, make_merge_block(report_a_id=report_id, report_b_id=report_id))


def test_duplicate_active_merge_block_is_rejected(session: Session) -> None:
    low, high = ordered_pair()
    _insert(session, make_merge_block(report_a_id=low, report_b_id=high))

    with pytest.raises(IntegrityError, match="idx_merge_blocks_pair_unique"):
        _insert(session, make_merge_block(report_a_id=low, report_b_id=high))


@pytest.mark.parametrize("table", ["incidents", "incident_reports", "merge_blocks"])
def test_updated_at_trigger_is_attached(session: Session, table: str) -> None:
    triggers = session.execute(
        text(
            "SELECT tgname FROM pg_trigger WHERE tgrelid = CAST(:table AS regclass) "
            "AND NOT tgisinternal"
        ),
        {"table": table},
    ).scalars()
    assert f"trg_{table}_updated_at" in set(triggers)


def test_open_incident_indexes_are_partial(session: Session) -> None:
    rows = session.execute(
        text(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE indexname IN ('idx_incidents_centroid_open', 'idx_incidents_priority_open')"
        )
    )
    definitions = {name: definition for name, definition in rows}
    assert "gist" in definitions["idx_incidents_centroid_open"]
    for definition in definitions.values():
        assert "'open'" in definition
        assert "deleted_at IS NULL" in definition
    assert "priority DESC" in definitions["idx_incidents_priority_open"]


def test_events_have_the_stream_cursor_index(session: Session) -> None:
    definition = session.execute(
        text(
            "SELECT indexdef FROM pg_indexes WHERE indexname = 'idx_incident_events_created_at_id'"
        )
    ).scalar_one()
    assert "incident_events" in definition
    assert "(created_at, id)" in definition


def test_incident_query_round_trip(session: Session) -> None:
    _insert(session, make_incident(damage_type="flooding", priority=70))
    stored = session.scalars(select(Incident)).one()
    assert stored.damage_type == "flooding"
    assert stored.priority == 70


@pytest.mark.parametrize(
    ("deleted", "removed_by_event"),
    [(True, False), (False, True)],
    ids=["deleted_without_event", "event_without_deleted"],
)
def test_link_removal_needs_both_deleted_at_and_event(
    session: Session, deleted: bool, removed_by_event: bool
) -> None:
    link = make_link(
        deleted_at=datetime.now(UTC) if deleted else None,
        removed_by_event_id=uuid.uuid4() if removed_by_event else None,
    )

    with pytest.raises(IntegrityError, match="ck_incident_reports_removed_together"):
        _insert(session, link)


# Migration 0008: `closed_reason` is set exactly when the incident is closed, and is one of
# the four reasons.


def test_closed_incident_without_a_reason_is_rejected(session: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_incidents_closed_reason"):
        _insert(session, make_incident(status=IncidentStatus.CLOSED, closed_reason=None))


def test_open_incident_with_a_reason_is_rejected(session: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_incidents_closed_reason"):
        _insert(session, make_incident(status=IncidentStatus.OPEN, closed_reason="resolved"))


def test_unknown_closed_reason_is_rejected(session: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_incidents_closed_reason_value"):
        _insert(session, make_incident(status=IncidentStatus.CLOSED, closed_reason="bored"))


@pytest.mark.parametrize("reason", ["resolved", "duplicate", "not_actionable", "invalid"])
def test_each_closed_reason_is_accepted(session: Session, reason: str) -> None:
    _insert(session, make_incident(status=IncidentStatus.CLOSED, closed_reason=reason))


def test_merged_incident_without_a_reason_is_accepted(session: Session) -> None:
    _insert(
        session,
        make_incident(
            status=IncidentStatus.MERGED, merged_into_id=uuid.uuid4(), closed_reason=None
        ),
    )
