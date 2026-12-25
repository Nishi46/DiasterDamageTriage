"""The R1 locks under real concurrency: each thread has its own session and transaction.

Modelled on `test_extraction_idempotency.py`. Every thread commits or rolls back and closes
its session before the test ends, so the next test's truncation never waits on it.
"""

import threading
import time
import uuid
from collections.abc import Callable, Collection
from itertools import combinations
from typing import ClassVar

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import Actor, IncidentStatus
from app.managers.merge_manager import SpatialMergeManager
from app.models.incidents import Incident, IncidentReport, MergeBlock
from app.repositories.incident_repository import IncidentRepository, LockedIncident
from tests.merge.helpers import Added, SpyPriority, add_report, place_report, unit_vector

BASE = unit_vector(51)
JOIN_TIMEOUT_S = 10
LOCK_WAIT_S = 0.5


def _manager(**kwargs: object) -> SpatialMergeManager:
    return SpatialMergeManager(Settings(_env_file=None), SpyPriority(), **kwargs)  # type: ignore[arg-type]


def _committed_report(session_factory: sessionmaker[Session], **kwargs: object) -> Added:
    with session_factory() as session:
        added = add_report(session, embedding=BASE, **kwargs)  # type: ignore[arg-type]
        session.commit()
        return added


def _run(target: Callable[[], None], errors: list[BaseException]) -> threading.Thread:
    def guarded() -> None:
        try:
            target()
        except BaseException as err:
            errors.append(err)

    thread = threading.Thread(target=guarded)
    thread.start()
    return thread


def _place_in_own_session(
    session_factory: sessionmaker[Session],
    added: Added,
    manager: SpatialMergeManager,
    before: Callable[[], object] = lambda: None,
) -> Callable[[], None]:
    def run() -> None:
        with session_factory() as session:
            before()
            manager.place(session, added.report_id, added.extraction_id)
            session.commit()

    return run


def _count(session: Session, model: type, *where: object) -> int:
    return session.scalar(select(func.count()).select_from(model).where(*where)) or 0  # type: ignore[arg-type]


@pytest.mark.parametrize("repeat", range(20))
def test_simultaneous_same_spot_makes_one_incident(
    session_factory: sessionmaker[Session], repeat: int
) -> None:
    reports = [_committed_report(session_factory) for _ in range(2)]
    barrier = threading.Barrier(2, timeout=JOIN_TIMEOUT_S)
    errors: list[BaseException] = []

    threads = [
        _run(_place_in_own_session(session_factory, added, _manager(), barrier.wait), errors)
        for added in reports
    ]
    for thread in threads:
        thread.join(timeout=JOIN_TIMEOUT_S)

    assert errors == []
    assert not any(thread.is_alive() for thread in threads)
    with session_factory() as session:
        assert _count(session, Incident) == 1
        assert _count(session, IncidentReport, IncidentReport.deleted_at.is_(None)) == 2
        assert session.scalar(select(Incident.report_count)) == 2


class PausesAfterTypeLock(IncidentRepository):
    """Signals once it holds the type lock, then waits to be released."""

    locked = threading.Event()
    release = threading.Event()

    def lock_type(self, damage_type: str | None) -> None:
        super().lock_type(damage_type)
        self.locked.set()
        assert self.release.wait(JOIN_TIMEOUT_S)


@pytest.fixture
def paused() -> type[PausesAfterTypeLock]:
    PausesAfterTypeLock.locked = threading.Event()
    PausesAfterTypeLock.release = threading.Event()
    return PausesAfterTypeLock


def test_same_type_waits_for_the_type_lock(
    session_factory: sessionmaker[Session], paused: type[PausesAfterTypeLock]
) -> None:
    holder = _committed_report(session_factory)
    other = _committed_report(session_factory)
    errors: list[BaseException] = []

    first = _run(_place_in_own_session(session_factory, holder, _manager(writes=paused)), errors)
    assert paused.locked.wait(JOIN_TIMEOUT_S)
    second = _run(_place_in_own_session(session_factory, other, _manager()), errors)
    second.join(timeout=LOCK_WAIT_S)
    second_waited = second.is_alive()
    paused.release.set()
    first.join(timeout=JOIN_TIMEOUT_S)
    second.join(timeout=JOIN_TIMEOUT_S)

    assert errors == []
    assert second_waited
    with session_factory() as session:
        # Once released, the waiting report of the same type sees the first one and joins.
        assert _count(session, Incident) == 1


def test_another_type_finishes_while_the_type_lock_is_held(
    session_factory: sessionmaker[Session], paused: type[PausesAfterTypeLock]
) -> None:
    holder = _committed_report(session_factory)
    other = _committed_report(session_factory, damage_type="flooding")
    errors: list[BaseException] = []

    first = _run(_place_in_own_session(session_factory, holder, _manager(writes=paused)), errors)
    assert paused.locked.wait(JOIN_TIMEOUT_S)
    try:
        second = _run(_place_in_own_session(session_factory, other, _manager()), errors)
        second.join(timeout=JOIN_TIMEOUT_S)
        finished_while_held = not second.is_alive() and not paused.release.is_set()
    finally:
        paused.release.set()
        first.join(timeout=JOIN_TIMEOUT_S)

    assert errors == []
    assert finished_while_held
    with session_factory() as session:
        assert _count(session, Incident) == 2


@pytest.mark.parametrize("repeat", range(5))
def test_split_and_place_at_once_do_not_deadlock(
    session_factory: sessionmaker[Session], repeat: int
) -> None:
    manager = _manager()
    with session_factory() as session:
        placed = [place_report(session, manager, embedding=BASE) for _ in range(3)]
        session.commit()
    incident_id = placed[0].incident_id
    newcomer = _committed_report(session_factory)
    barrier = threading.Barrier(2, timeout=JOIN_TIMEOUT_S)
    errors: list[BaseException] = []

    def split() -> None:
        with session_factory() as session:
            barrier.wait()
            manager.split(
                session,
                incident_id=incident_id,
                report_ids=[placed[2].report_id],
                actor=Actor.DISPATCHER,
            )
            session.commit()

    threads = [
        _run(split, errors),
        _run(_place_in_own_session(session_factory, newcomer, manager, barrier.wait), errors),
    ]
    for thread in threads:
        thread.join(timeout=JOIN_TIMEOUT_S)

    assert not any(thread.is_alive() for thread in threads), "deadlock"
    assert errors == []
    with session_factory() as session:
        _assert_consistent(session)
        assert _count(session, IncidentReport, IncidentReport.deleted_at.is_(None)) == 4


def _assert_consistent(session: Session) -> None:
    """Active links match `report_count`, and no incident holds a blocked pair."""
    members: dict[uuid.UUID, set[uuid.UUID]] = {}
    for incident_id, report_id in session.execute(
        select(IncidentReport.incident_id, IncidentReport.report_id).where(
            IncidentReport.deleted_at.is_(None)
        )
    ):
        members.setdefault(incident_id, set()).add(report_id)
    for incident_id, report_count in session.execute(
        select(Incident.id, Incident.report_count).where(Incident.status == "open")
    ):
        assert report_count == len(members.get(incident_id, set()))
    blocks = {
        tuple(row)
        for row in session.execute(select(MergeBlock.report_a_id, MergeBlock.report_b_id))
    }
    for reports in members.values():
        for pair in combinations(sorted(reports), 2):
            assert pair not in blocks


class SignalsBeforeRowLock(IncidentRepository):
    """Records the placer's backend PID and the incidents it is about to lock, then locks."""

    about_to_lock: ClassVar[threading.Event] = threading.Event()
    pid: ClassVar[int | None] = None
    requested: ClassVar[list[uuid.UUID]] = []

    def lock_incidents(self, incident_ids: Collection[uuid.UUID]) -> list[LockedIncident]:
        cls = type(self)
        cls.pid = self._session.execute(select(func.pg_backend_pid())).scalar_one()
        cls.requested.extend(incident_ids)
        cls.about_to_lock.set()
        return super().lock_incidents(incident_ids)


@pytest.fixture
def signals() -> type[SignalsBeforeRowLock]:
    SignalsBeforeRowLock.about_to_lock = threading.Event()
    SignalsBeforeRowLock.pid = None
    SignalsBeforeRowLock.requested = []
    return SignalsBeforeRowLock


def test_closed_while_waiting_for_row_lock(
    session_factory: sessionmaker[Session], signals: type[SignalsBeforeRowLock]
) -> None:
    with session_factory() as session:
        first = place_report(session, _manager(), embedding=BASE)
        session.commit()
    newcomer = _committed_report(session_factory)
    errors: list[BaseException] = []

    with session_factory() as dispatcher:
        dispatcher.execute(
            select(Incident.id).where(Incident.id == first.incident_id).with_for_update()
        )
        placing = _run(
            _place_in_own_session(session_factory, newcomer, _manager(writes=signals)), errors
        )
        assert signals.about_to_lock.wait(JOIN_TIMEOUT_S)
        assert signals.pid is not None
        _wait_until_blocked_on_a_row_lock(session_factory, signals.pid)
        dispatcher.execute(
            update(Incident)
            .where(Incident.id == first.incident_id)
            .values(status=IncidentStatus.CLOSED, closed_reason="resolved")
        )
        dispatcher.commit()
    placing.join(timeout=JOIN_TIMEOUT_S)

    assert errors == []
    assert not placing.is_alive()
    # The search found the open incident and asked to lock it, so only the check made under
    # the lock can have turned it away.
    assert first.incident_id in signals.requested
    with session_factory() as session:
        incident_id = session.scalar(
            select(IncidentReport.incident_id).where(
                IncidentReport.report_id == newcomer.report_id,
                IncidentReport.deleted_at.is_(None),
            )
        )
        assert incident_id is not None
        assert incident_id != first.incident_id
        assert _count(session, IncidentReport, IncidentReport.incident_id == first.incident_id) == 1


def _wait_until_blocked_on_a_row_lock(session_factory: sessionmaker[Session], pid: int) -> None:
    """Waits until that backend waits on another transaction, which is how Postgres shows a
    `FOR UPDATE` blocked on a row lock. Only that PID counts, so other tests and agents
    sharing the server can't satisfy it."""
    deadline = time.monotonic() + JOIN_TIMEOUT_S
    with session_factory() as session:
        while time.monotonic() < deadline:
            waiting = session.execute(
                text(
                    "SELECT count(*) FROM pg_locks"
                    " WHERE pid = :pid AND pid <> pg_backend_pid()"
                    " AND NOT granted AND locktype = 'transactionid'"
                ),
                {"pid": pid},
            ).scalar_one()
            session.rollback()
            if waiting:
                return
            time.sleep(0.01)
    raise AssertionError("place never waited on the incident row lock")
