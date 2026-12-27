"""The incident page's work order summary (Feature 8, task 22)."""

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.domain.enums import IncidentStatus, WorkOrderStatus
from app.repositories.work_order_repository import RepositoryWorkOrderSummaryReader
from tests.factories import make_work_order
from tests.work_order_helpers import (
    ACTOR,
    bump_incident,
    incident_version,
    make_work_order_manager,
    seed_open,
)


def test_no_order_means_no_summary(session: Session) -> None:
    incident_id = seed_open(session)

    assert RepositoryWorkOrderSummaryReader(session).summary_for(incident_id) is None


def test_a_fresh_draft_cannot_be_drafted_again(session: Session) -> None:
    incident_id = seed_open(session)
    record = make_work_order_manager(session).draft(incident_id, actor_name=ACTOR).view.record

    summary = RepositoryWorkOrderSummaryReader(session).summary_for(incident_id)

    assert summary is not None
    assert summary.id == record.id
    assert summary.status == WorkOrderStatus.DRAFT.value
    assert summary.is_stale is False
    assert summary.stale_reason is None
    assert summary.description_source == "template"
    assert summary.can_draft is False


def test_a_stale_draft_shows_its_reason(session: Session) -> None:
    incident_id = seed_open(session)
    make_work_order_manager(session).draft(incident_id, actor_name=ACTOR)
    bump_incident(session, incident_id)

    summary = RepositoryWorkOrderSummaryReader(session).summary_for(incident_id)

    assert summary is not None
    assert summary.is_stale is True
    assert summary.stale_reason == "INCIDENT_CHANGED"


def test_approved_at_the_current_version_blocks_a_new_draft(session: Session) -> None:
    incident_id = seed_open(session)
    session.add(
        make_work_order(
            incident_id,
            status=WorkOrderStatus.APPROVED,
            incident_version=incident_version(session, incident_id),
        )
    )
    session.commit()
    reader = RepositoryWorkOrderSummaryReader(session)

    first = reader.summary_for(incident_id)
    assert first is not None
    assert first.status == "approved"
    assert first.decided_by is not None
    assert first.can_draft is False

    bump_incident(session, incident_id)
    after = reader.summary_for(incident_id)
    assert after is not None
    assert after.can_draft is True
    assert after.is_stale is False  # decided orders are never stale


def test_rejected_order_allows_drafting_while_open(session: Session) -> None:
    incident_id = seed_open(session)
    session.add(make_work_order(incident_id, status=WorkOrderStatus.REJECTED))
    session.commit()

    summary = RepositoryWorkOrderSummaryReader(session).summary_for(incident_id)

    assert summary is not None
    assert summary.rejection_reason is not None
    assert summary.can_draft is True


def test_a_closed_incident_cannot_be_drafted(session: Session) -> None:
    incident_id = seed_open(session)
    session.add(make_work_order(incident_id, status=WorkOrderStatus.REJECTED))
    session.commit()
    bump_incident(
        session, incident_id, status=IncidentStatus.CLOSED.value, closed_reason="resolved"
    )

    summary = RepositoryWorkOrderSummaryReader(session).summary_for(incident_id)

    assert summary is not None
    assert summary.can_draft is False


@contextmanager
def _count_queries(session: Session) -> Iterator[list[str]]:
    statements: list[str] = []
    engine = session.get_bind()

    def record(*args: Any) -> None:
        statements.append(str(args[2]))

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


def _no_order(session: Session) -> uuid.UUID:
    return seed_open(session)


def _draft(session: Session) -> uuid.UUID:
    incident_id = seed_open(session)
    make_work_order_manager(session).draft(incident_id, actor_name=ACTOR)
    return incident_id


def _approved(session: Session) -> uuid.UUID:
    incident_id = seed_open(session)
    session.add(
        make_work_order(
            incident_id,
            status=WorkOrderStatus.APPROVED,
            incident_version=incident_version(session, incident_id),
        )
    )
    session.commit()
    return incident_id


@pytest.mark.parametrize(
    ("seed", "queries"),
    [(_no_order, 1), (_draft, 2), (_approved, 2)],
    ids=["no_order", "draft", "decided"],
)
def test_the_summary_takes_at_most_two_queries(
    session: Session, seed: Callable[[Session], uuid.UUID], queries: int
) -> None:
    """The incident page reads the slot on every load: the slot's order (with whether an
    approved order matches the incident's current version), then the incident."""
    incident_id = seed(session)
    reader = RepositoryWorkOrderSummaryReader(session)

    with _count_queries(session) as statements:
        reader.summary_for(incident_id)

    assert len(statements) == queries
