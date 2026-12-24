import logging
import threading

import pytest

from app.worker.lease import HEARTBEATS_PER_LEASE, LeaseKeeper, heartbeat_interval_s

INTERVAL_S = 0.01
# Generous upper bound for a few beats to happen on a loaded machine; the wait ends early.
WAIT_S = 2.0
# Long enough for several more beats, had any been scheduled.
SETTLE_S = INTERVAL_S * 5


class CountingHeartbeat:
    def __init__(self, *, fail_on: int | None = None, error_on: int | None = None) -> None:
        self.count = 0
        self._fail_on = fail_on
        self._error_on = error_on
        self.reached = threading.Event()
        self.target = 3

    def __call__(self) -> bool:
        self.count += 1
        if self.count >= self.target:
            self.reached.set()
        if self._error_on is not None and self.count >= self._error_on:
            raise RuntimeError("database went away")
        return not (self._fail_on is not None and self.count >= self._fail_on)


def test_interval_is_a_third_of_the_lease() -> None:
    assert HEARTBEATS_PER_LEASE == 3
    assert heartbeat_interval_s(60) == 20


def test_beats_while_the_work_runs() -> None:
    beat = CountingHeartbeat()

    with LeaseKeeper(beat, interval_s=INTERVAL_S) as keeper:
        assert beat.reached.wait(WAIT_S)
        assert not keeper.lost.is_set()


def test_a_false_heartbeat_sets_lost_and_stops_beating() -> None:
    beat = CountingHeartbeat(fail_on=2)

    with LeaseKeeper(beat, interval_s=INTERVAL_S) as keeper:
        assert keeper.lost.wait(WAIT_S)
        keeper.join(WAIT_S)
        threading.Event().wait(SETTLE_S)

    assert beat.count == 2


def test_an_exception_counts_as_lost_and_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    beat = CountingHeartbeat(error_on=1)

    with caplog.at_level(logging.WARNING), LeaseKeeper(beat, interval_s=INTERVAL_S) as keeper:
        assert keeper.lost.wait(WAIT_S)

    assert "database went away" in caplog.text


def test_the_thread_has_ended_after_exit() -> None:
    beat = CountingHeartbeat()

    with LeaseKeeper(beat, interval_s=INTERVAL_S) as keeper:
        assert beat.reached.wait(WAIT_S)

    assert not keeper.alive
    beats = beat.count
    threading.Event().wait(SETTLE_S)
    assert not keeper.lost.is_set()
    assert beat.count == beats


def test_exit_does_not_wait_for_the_next_beat() -> None:
    beat = CountingHeartbeat()
    keeper = LeaseKeeper(beat, interval_s=3600)

    def enter_and_exit() -> None:
        with keeper:
            pass

    # Run in a thread so a keeper that waits out its interval fails here instead of hanging.
    runner = threading.Thread(target=enter_and_exit, daemon=True)
    runner.start()
    runner.join(WAIT_S)

    assert not runner.is_alive(), "exit waited for the next beat"
    assert not keeper.alive
    assert beat.count == 0
