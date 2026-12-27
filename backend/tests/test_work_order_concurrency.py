"""Work order actions under real concurrency (Feature 8, task 17). Each thread has its own
session and closes it before the test ends, so the next truncation never waits on it."""

import threading
import uuid
from collections.abc import Callable

import pytest
from psycopg.errors import LockNotAvailable
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import ApiError
from app.config import Settings
from app.domain import error_codes
from app.domain.enums import EventKind, WorkOrderStatus
from app.domain.work_orders import DraftOutcome, WorkOrderView
from app.managers.merge_manager import SpatialMergeManager
from app.models.incidents import Incident
from app.models.work_orders import WorkOrder
from app.repositories.incident_repository import IncidentRepository
from tests.merge.helpers import (
    TOWN,
    SpyPriority,
    add_report,
    metres_east,
    place_report,
    unit_vector,
)
from tests.work_order_helpers import (
    ACTOR,
    bump_incident,
    count_orders,
    make_work_order_manager,
    seed_open,
    work_order_events,
)

JOIN_TIMEOUT_S = 10
LOCK_WAIT_S = 0.5
BASE = unit_vector(71)


def _run(target: Callable[[], None], errors: list[BaseException]) -> threading.Thread:
    def guarded() -> None:
        try:
            target()
        except BaseException as err:
            errors.append(err)

    thread = threading.Thread(target=guarded)
    thread.start()
    return thread


@pytest.mark.parametrize("repeat", range(10))
def test_simultaneous_drafts_make_one_row(
    session_factory: sessionmaker[Session], repeat: int
) -> None:
    """Edge 8, template mode."""
    with session_factory() as setup:
        incident_id = seed_open(setup)
    barrier = threading.Barrier(2, timeout=JOIN_TIMEOUT_S)
    outcomes: list[DraftOutcome] = []
    errors: list[BaseException] = []

    def draft() -> None:
        with session_factory() as session:
            manager = make_work_order_manager(session)
            barrier.wait()
            outcomes.append(manager.draft(incident_id, actor_name=ACTOR))

    threads = [_run(draft, errors) for _ in range(2)]
    for thread in threads:
        thread.join(JOIN_TIMEOUT_S)

    assert errors == []
    assert sorted(o.created for o in outcomes) == [False, True]
    assert outcomes[0].view.record.id == outcomes[1].view.record.id
    with session_factory() as check:
        assert count_orders(check, incident_id) == 1
        assert len(work_order_events(check, incident_id)) == 1


def _draft(session_factory: sessionmaker[Session]) -> tuple[uuid.UUID, uuid.UUID]:
    with session_factory() as session:
        incident_id = seed_open(session)
        record = make_work_order_manager(session).draft(incident_id, actor_name=ACTOR).view.record
        return incident_id, record.id


@pytest.mark.parametrize("merge_commits", [True, False], ids=["commit", "rollback"])
def test_approve_waits_for_incident_lock_then_sees_new_version(
    session_factory: sessionmaker[Session], merge_commits: bool
) -> None:
    """Edge 6: a merge in flight holds the incident row; approve waits, then checks the
    version it sees under its own lock."""
    incident_id, order_id = _draft(session_factory)
    results: list[WorkOrderView] = []
    errors: list[BaseException] = []

    with session_factory() as merging:
        IncidentRepository(merging).lock_incidents([incident_id])
        merging.execute(
            update(Incident).where(Incident.id == incident_id).values(version=Incident.version + 1)
        )

        def approve() -> None:
            with session_factory() as session:
                results.append(
                    make_work_order_manager(session).approve(order_id, version=0, actor_name=ACTOR)
                )

        thread = _run(approve, errors)
        thread.join(LOCK_WAIT_S)
        assert thread.is_alive(), "approve must wait for the incident row lock"
        if merge_commits:
            merging.commit()
        else:
            merging.rollback()
        thread.join(JOIN_TIMEOUT_S)

    assert not thread.is_alive()
    if merge_commits:
        assert results == []
        assert len(errors) == 1
        assert isinstance(errors[0], ApiError)
        assert errors[0].code == error_codes.WORK_ORDER_STALE
    else:
        assert errors == []
        assert results[0].record.status is WorkOrderStatus.APPROVED


@pytest.mark.parametrize("repeat", range(10))
def test_approve_and_place_never_deadlock(
    session_factory: sessionmaker[Session], repeat: int
) -> None:
    """A join into the same incident races an approve. Either the approve wins (and the
    join then makes the approved copy out of date, which is fine), or it sees the join and
    returns 409. It never approves against a version other than the one it checked."""
    merge = SpatialMergeManager(Settings(_env_file=None), SpyPriority())
    with session_factory() as setup:
        first = place_report(setup, merge, at=TOWN, embedding=BASE)
        setup.commit()
        incident_id = first.incident_id
        order_id = (
            make_work_order_manager(setup).draft(incident_id, actor_name=ACTOR).view.record.id
        )
        joiner = add_report(setup, at=metres_east(TOWN, 15), embedding=BASE)
        setup.commit()
    barrier = threading.Barrier(2, timeout=JOIN_TIMEOUT_S)
    errors: list[BaseException] = []
    approved: list[WorkOrderView] = []

    def approve() -> None:
        with session_factory() as session:
            manager = make_work_order_manager(session)
            barrier.wait()
            approved.append(manager.approve(order_id, version=0, actor_name=ACTOR))

    def place() -> None:
        with session_factory() as session:
            barrier.wait()
            merge.place(session, joiner.report_id, joiner.extraction_id)
            session.commit()

    threads = [_run(approve, errors), _run(place, errors)]
    for thread in threads:
        thread.join(JOIN_TIMEOUT_S)

    assert not any(t.is_alive() for t in threads), "deadlock or a hung thread"
    non_api = [e for e in errors if not isinstance(e, ApiError)]
    assert non_api == []
    api_errors = [e for e in errors if isinstance(e, ApiError)]
    assert all(e.code == error_codes.WORK_ORDER_STALE for e in api_errors)
    assert len(approved) + len(api_errors) == 1
    with session_factory() as check:
        events = work_order_events(check, incident_id)
        if approved:
            approved_event = next(
                e for e in events if e.kind == EventKind.WORK_ORDER_APPROVED.value
            )
            # The draft was made at the version the approve checked against.
            assert (
                approved_event.evidence["incident_version"] == approved[0].record.incident_version
            )
            joined_version = check.scalar(
                select(Incident.version).where(Incident.id == incident_id)
            )
            assert joined_version == approved[0].record.incident_version + 1


@pytest.mark.parametrize("repeat", range(5))
def test_update_and_reject_race(session_factory: sessionmaker[Session], repeat: int) -> None:
    """Edge 7 with a decision: exactly one wins."""
    _, order_id = _draft(session_factory)
    barrier = threading.Barrier(2, timeout=JOIN_TIMEOUT_S)
    errors: list[BaseException] = []
    wins: list[str] = []

    def update_it() -> None:
        with session_factory() as session:
            manager = make_work_order_manager(session)
            barrier.wait()
            manager.update(order_id, version=0, edits={"title": "Edited"})
            wins.append("update")

    def reject_it() -> None:
        with session_factory() as session:
            manager = make_work_order_manager(session)
            barrier.wait()
            manager.reject(order_id, version=0, reason="Duplicate", actor_name=ACTOR)
            wins.append("reject")

    threads = [_run(update_it, errors), _run(reject_it, errors)]
    for thread in threads:
        thread.join(JOIN_TIMEOUT_S)

    assert len(wins) == 1
    assert len(errors) == 1
    assert isinstance(errors[0], ApiError)
    assert errors[0].code in (error_codes.VERSION_CONFLICT, error_codes.WORK_ORDER_NOT_DRAFT)


def _lock_order(session: Session, order_id: uuid.UUID) -> None:
    session.execute(select(WorkOrder.id).where(WorkOrder.id == order_id).with_for_update())


def test_approve_waits_for_the_order_lock_then_sees_the_new_version(
    session_factory: sessionmaker[Session],
) -> None:
    """An edit in flight holds the order row: approve waits for it, then checks the
    version it reads under its own lock, so it can't approve what the dispatcher didn't see."""
    _, order_id = _draft(session_factory)
    errors: list[BaseException] = []

    with session_factory() as editing:
        _lock_order(editing, order_id)

        def approve() -> None:
            with session_factory() as session:
                make_work_order_manager(session).approve(order_id, version=0, actor_name=ACTOR)

        thread = _run(approve, errors)
        thread.join(LOCK_WAIT_S)
        assert thread.is_alive(), "approve must wait for the order row lock"
        editing.execute(
            update(WorkOrder).where(WorkOrder.id == order_id).values(version=WorkOrder.version + 1)
        )
        editing.commit()
        thread.join(JOIN_TIMEOUT_S)

    assert not thread.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], ApiError)
    assert errors[0].code == error_codes.VERSION_CONFLICT
    with session_factory() as check:
        row = check.scalars(select(WorkOrder).where(WorkOrder.id == order_id)).one()
        assert row.status == WorkOrderStatus.DRAFT.value


@pytest.mark.parametrize("repeat", range(10))
def test_approve_and_reject_race(session_factory: sessionmaker[Session], repeat: int) -> None:
    """Exactly one decision lands, with exactly one decision event."""
    incident_id, order_id = _draft(session_factory)
    barrier = threading.Barrier(2, timeout=JOIN_TIMEOUT_S)
    errors: list[BaseException] = []
    wins: list[str] = []

    def approve_it() -> None:
        with session_factory() as session:
            manager = make_work_order_manager(session)
            barrier.wait()
            manager.approve(order_id, version=0, actor_name=ACTOR)
            wins.append("approve")

    def reject_it() -> None:
        with session_factory() as session:
            manager = make_work_order_manager(session)
            barrier.wait()
            manager.reject(order_id, version=0, reason="Duplicate", actor_name=ACTOR)
            wins.append("reject")

    threads = [_run(approve_it, errors), _run(reject_it, errors)]
    for thread in threads:
        thread.join(JOIN_TIMEOUT_S)

    assert len(wins) == 1
    assert len(errors) == 1
    assert isinstance(errors[0], ApiError)
    assert errors[0].code in (error_codes.VERSION_CONFLICT, error_codes.WORK_ORDER_NOT_DRAFT)
    decisions = {EventKind.WORK_ORDER_APPROVED.value, EventKind.WORK_ORDER_REJECTED.value}
    with session_factory() as check:
        events = [e for e in work_order_events(check, incident_id) if e.kind in decisions]
        assert len(events) == 1


def _incident_is_locked(session_factory: sessionmaker[Session], incident_id: uuid.UUID) -> bool:
    with session_factory() as probe:
        try:
            probe.execute(
                select(Incident.id).where(Incident.id == incident_id).with_for_update(nowait=True)
            )
        except OperationalError as err:
            assert isinstance(err.orig, LockNotAvailable)
            return True
        finally:
            probe.rollback()
        return False


@pytest.mark.parametrize("action", ["approve", "refresh"])
def test_the_incident_is_locked_before_the_order(
    session_factory: sessionmaker[Session], action: str
) -> None:
    """R1 step 2: while approve or refresh waits on the order row, it already holds the
    incident row, so nothing can lock an order and then its incident."""
    incident_id, order_id = _draft(session_factory)
    if action == "refresh":
        with session_factory() as setup:
            bump_incident(setup, incident_id)
    errors: list[BaseException] = []

    with session_factory() as editing:
        _lock_order(editing, order_id)

        def act() -> None:
            with session_factory() as session:
                manager = make_work_order_manager(session)
                if action == "approve":
                    manager.approve(order_id, version=0, actor_name=ACTOR)
                else:
                    manager.refresh(order_id, version=0)

        thread = _run(act, errors)
        thread.join(LOCK_WAIT_S)
        assert thread.is_alive(), f"{action} must wait for the order row lock"
        assert _incident_is_locked(session_factory, incident_id)
        editing.rollback()
        thread.join(JOIN_TIMEOUT_S)

    assert not thread.is_alive()
    assert errors == []
    assert not _incident_is_locked(session_factory, incident_id)


def test_refresh_waits_for_the_incident_lock(session_factory: sessionmaker[Session]) -> None:
    """A merge in flight holds the incident row: refresh waits for it before writing."""
    incident_id, order_id = _draft(session_factory)
    with session_factory() as setup:
        bump_incident(setup, incident_id)
    errors: list[BaseException] = []

    with session_factory() as merging:
        IncidentRepository(merging).lock_incidents([incident_id])

        def refresh() -> None:
            with session_factory() as session:
                make_work_order_manager(session).refresh(order_id, version=0)

        thread = _run(refresh, errors)
        thread.join(LOCK_WAIT_S)
        assert thread.is_alive(), "refresh must wait for the incident row lock"
        merging.rollback()
        thread.join(JOIN_TIMEOUT_S)

    assert not thread.is_alive()
    assert errors == []
