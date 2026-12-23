import threading
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import ApiError
from app.domain.enums import SourceType
from app.domain.intake import SubmitResult
from app.media.local import LocalMediaStore
from app.models.queue_jobs import QueueJob
from app.models.reports import Report
from app.rate_limit import RateLimiter
from tests import images
from tests.intake_helpers import build_manager, command, local_media


class CountingLimiter(RateLimiter):
    def __init__(self, limit: int) -> None:
        super().__init__({"intake": limit})
        self.calls = 0

    def hit(self, bucket: str, key: str):  # type: ignore[no-untyped-def]
        self.calls += 1
        return super().hit(bucket, key)


@pytest.fixture
def media(tmp_path: Path) -> LocalMediaStore:
    return local_media(tmp_path)


def count(session: Session, model: type[Report] | type[QueueJob]) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_same_id_twice_returns_the_same_report(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    # Edge case 8: the connection dropped after commit and the phone retried.
    limiter = CountingLimiter(10)
    manager = build_manager(session, session_factory, media, limiter=limiter)
    cmd = command(photo=images.jpeg())

    first = manager.submit(cmd)
    second = manager.submit(cmd)

    assert first.created is True
    assert second.created is False
    assert second.receipt == first.receipt
    assert count(session, Report) == 1
    assert count(session, QueueJob) == 1
    # The repeat never reached the limiter.
    assert limiter.calls == 1


def test_the_eleventh_new_submission_is_rate_limited(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    manager = build_manager(session, session_factory, media, limiter=RateLimiter({"intake": 10}))
    for _ in range(10):
        manager.submit(command())

    with pytest.raises(ApiError) as err:
        manager.submit(command())

    assert err.value.status == 429
    assert err.value.code == "RATE_LIMITED"
    retry_after = int(err.value.headers["Retry-After"])
    assert 1 <= retry_after <= 60
    assert count(session, Report) == 10


def test_a_repeat_after_the_limit_is_reached_is_still_returned(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    manager = build_manager(session, session_factory, media, limiter=RateLimiter({"intake": 2}))
    first = command()
    manager.submit(first)
    manager.submit(command())
    with pytest.raises(ApiError):
        manager.submit(command())

    repeat = manager.submit(first)

    assert repeat.created is False


def test_limits_are_per_ip(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    manager = build_manager(session, session_factory, media, limiter=RateLimiter({"intake": 1}))
    manager.submit(command(client_ip="198.51.100.1"))
    manager.submit(command(client_ip="198.51.100.2"))
    assert count(session, Report) == 2


def test_simulator_traffic_is_never_limited(
    session: Session, session_factory: sessionmaker[Session], media: LocalMediaStore
) -> None:
    limiter = CountingLimiter(1)
    manager = build_manager(session, session_factory, media, limiter=limiter)
    for n in range(5):
        manager.submit(
            command(
                client_submission_id=f"sim:run:{n}", simulator=True, source=SourceType.SIMULATOR
            )
        )
    assert count(session, Report) == 5
    assert limiter.calls == 0


class BarrierMediaStore(LocalMediaStore):
    """Holds every put until both attempts have passed the repeat check."""

    def __init__(self, root: Path, barrier: threading.Barrier) -> None:
        super().__init__(root=root, public_base_url="/media")
        self._barrier = barrier

    def put(self, key: str, data: bytes, content_type: str) -> None:
        super().put(key, data, content_type)
        self._barrier.wait(timeout=10)


def test_two_attempts_with_the_same_id_at_once(
    session_factory: sessionmaker[Session], db_engine: object, tmp_path: Path
) -> None:
    # Edge case 9: both pass the repeat check, one insert wins, the loser returns the winner.
    barrier = threading.Barrier(2)
    media = BarrierMediaStore(tmp_path, barrier)
    cmd = command(photo=images.jpeg())
    results: list[SubmitResult] = []
    errors: list[BaseException] = []

    def attempt(ip: str) -> None:
        try:
            with session_factory() as own_session:
                manager = build_manager(own_session, session_factory, media)
                results.append(manager.submit(replace(cmd, client_ip=ip)))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=attempt, args=(ip,)) for ip in ("10.0.0.1", "10.0.0.2")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == []
    assert len(results) == 2
    assert sorted(r.created for r in results) == [False, True]
    assert results[0].receipt.report_id == results[1].receipt.report_id

    with session_factory() as check:
        assert count(check, Report) == 1
        assert count(check, QueueJob) == 1
        winner = check.scalars(select(Report)).one()
    # Only the winner's photo is left; the loser deleted its own.
    stored = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*.jpg"))
    assert stored == [winner.photo_key]
