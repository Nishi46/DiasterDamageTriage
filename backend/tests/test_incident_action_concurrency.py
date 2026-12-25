"""Dispatcher actions under real concurrency, through `IncidentActionManager`: each thread has
its own session, and every one commits or rolls back before the test ends."""

import threading
import uuid
from collections.abc import Callable

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import ApiError
from app.domain import error_codes
from app.domain.enums import ClosedReason, EventKind
from app.managers.incident_action_manager import IncidentActionManager
from app.models.incidents import Incident, IncidentEvent, IncidentReport
from tests.merge.helpers import Added, Placed, add_report, make_manager, place_report, unit_vector

BASE = unit_vector(61)
JOIN_TIMEOUT_S = 10
SAM = "Sam"


def _three_reports(session_factory: sessionmaker[Session]) -> list[Placed]:
    merge, _ = make_manager()
    with session_factory() as session:
        placed = [place_report(session, merge, embedding=BASE) for _ in range(3)]
        session.commit()
    assert len({p.incident_id for p in placed}) == 1
    return placed


def _version(session_factory: sessionmaker[Session], incident_id: uuid.UUID) -> int:
    with session_factory() as session:
        version: int = session.scalars(
            select(Incident.version).where(Incident.id == incident_id)
        ).one()
        return version


def _in_own_session(
    session_factory: sessionmaker[Session],
    barrier: threading.Barrier,
    action: Callable[[IncidentActionManager], object],
    outcomes: list[object],
) -> threading.Thread:
    def run() -> None:
        merge, spy = make_manager()
        with session_factory() as session:
            actions = IncidentActionManager(session=session, merge=merge, priority=spy)
            barrier.wait()
            try:
                outcomes.append(action(actions))
            except BaseException as err:  # the 409 is an outcome here, not a failure
                outcomes.append(err)

    thread = threading.Thread(target=run)
    thread.start()
    return thread


def _join(threads: list[threading.Thread]) -> None:
    for thread in threads:
        thread.join(timeout=JOIN_TIMEOUT_S)
    assert not any(thread.is_alive() for thread in threads), "deadlock"


def _codes(outcomes: list[object]) -> list[str]:
    return sorted(o.code for o in outcomes if isinstance(o, ApiError))


@pytest.mark.parametrize("repeat", range(10))
def test_two_splits_same_version_one_wins(
    session_factory: sessionmaker[Session], repeat: int
) -> None:
    placed = _three_reports(session_factory)
    incident_id = placed[0].incident_id
    version = _version(session_factory, incident_id)
    barrier = threading.Barrier(2, timeout=JOIN_TIMEOUT_S)
    outcomes: list[object] = []

    def split_off(report: Placed) -> Callable[[IncidentActionManager], object]:
        return lambda actions: actions.split(
            incident_id=incident_id,
            report_ids=[report.report_id],
            expected_version=version,
            actor_name=SAM,
        )

    threads = [
        _in_own_session(session_factory, barrier, split_off(report), outcomes)
        for report in placed[1:]
    ]
    _join(threads)

    assert len(outcomes) == 2
    assert _codes(outcomes) == [error_codes.VERSION_CONFLICT]
    assert _version(session_factory, incident_id) == version + 1


def _committed_newcomer(session_factory: sessionmaker[Session]) -> Added:
    with session_factory() as session:
        added = add_report(session, embedding=BASE)
        session.commit()
        return added


@pytest.mark.parametrize("repeat", range(50))
def test_split_and_place_never_deadlock(
    session_factory: sessionmaker[Session], repeat: int
) -> None:
    placed = _three_reports(session_factory)
    incident_id = placed[0].incident_id
    version = _version(session_factory, incident_id)
    newcomer = _committed_newcomer(session_factory)
    barrier = threading.Barrier(2, timeout=JOIN_TIMEOUT_S)
    outcomes: list[object] = []

    def place() -> None:
        merge, _ = make_manager()
        with session_factory() as session:
            barrier.wait()
            merge.place(session, newcomer.report_id, newcomer.extraction_id)
            session.commit()

    split = _in_own_session(
        session_factory,
        barrier,
        lambda a: a.split(
            incident_id=incident_id,
            report_ids=[placed[2].report_id],
            expected_version=version,
            actor_name=SAM,
        ),
        outcomes,
    )
    placer = threading.Thread(target=place)
    placer.start()
    _join([split, placer])

    # Placement may have bumped the version first; then the split is a clean 409.
    assert _codes(outcomes) in ([], [error_codes.VERSION_CONFLICT])
    with session_factory() as session:
        active = session.execute(
            select(IncidentReport.incident_id, func.count())
            .where(IncidentReport.deleted_at.is_(None))
            .group_by(IncidentReport.incident_id)
        ).all()
        counts = dict(
            session.execute(
                select(Incident.id, Incident.report_count).where(Incident.status == "open")
            ).all()
        )
    assert sum(n for _, n in active) == 4
    for incident, members in active:
        assert counts.get(incident) == members


@pytest.mark.parametrize("repeat", range(10))
def test_close_and_split_same_version_one_wins(
    session_factory: sessionmaker[Session], repeat: int
) -> None:
    placed = _three_reports(session_factory)
    incident_id = placed[0].incident_id
    version = _version(session_factory, incident_id)
    barrier = threading.Barrier(2, timeout=JOIN_TIMEOUT_S)
    outcomes: list[object] = []

    threads = [
        _in_own_session(
            session_factory,
            barrier,
            lambda a: a.split(
                incident_id=incident_id,
                report_ids=[placed[2].report_id],
                expected_version=version,
                actor_name=SAM,
            ),
            outcomes,
        ),
        _in_own_session(
            session_factory,
            barrier,
            lambda a: a.close(
                incident_id=incident_id,
                expected_version=version,
                reason=ClosedReason.RESOLVED,
                note=None,
                actor_name=SAM,
            ),
            outcomes,
        ),
    ]
    _join(threads)

    assert len(outcomes) == 2
    failures = [o for o in outcomes if isinstance(o, BaseException)]
    assert len(failures) == 1
    # A split that waited for the close sees a closed incident; a close that waited for
    # the split sees a new version. Either way exactly one action happened.
    assert _codes(outcomes) in (
        [error_codes.VERSION_CONFLICT],
        [error_codes.INCIDENT_CLOSED],
    )
    assert _version(session_factory, incident_id) == version + 1


def _status_change_count(session_factory: sessionmaker[Session], incident_id: uuid.UUID) -> int:
    with session_factory() as session:
        count: int = session.scalars(
            select(func.count())
            .select_from(IncidentEvent)
            .where(
                IncidentEvent.incident_id == incident_id,
                IncidentEvent.kind == EventKind.STATUS_CHANGE.value,
            )
        ).one()
        return count


@pytest.mark.parametrize("repeat", range(10))
def test_two_closes_same_version_one_wins(
    session_factory: sessionmaker[Session], repeat: int
) -> None:
    """Without the row lock in `_change_status` both closes read the old version and commit."""
    placed = _three_reports(session_factory)
    incident_id = placed[0].incident_id
    version = _version(session_factory, incident_id)
    barrier = threading.Barrier(2, timeout=JOIN_TIMEOUT_S)
    outcomes: list[object] = []

    def close(actions: IncidentActionManager) -> object:
        return actions.close(
            incident_id=incident_id,
            expected_version=version,
            reason=ClosedReason.RESOLVED,
            note=None,
            actor_name=SAM,
        )

    threads = [_in_own_session(session_factory, barrier, close, outcomes) for _ in range(2)]
    _join(threads)

    assert len(outcomes) == 2
    assert _codes(outcomes) == [error_codes.VERSION_CONFLICT]
    assert _status_change_count(session_factory, incident_id) == 1
    assert _version(session_factory, incident_id) == version + 1
