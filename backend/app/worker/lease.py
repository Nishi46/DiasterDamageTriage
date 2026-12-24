"""Keeps a claimed job's lease alive while it is processed.

The lease stays short (`QUEUE_LEASE_S`), so a killed worker's jobs are reclaimed quickly,
while a slow job (a long model call) keeps its lease by beating every third of it. When a
beat fails, `lost` is set and the run stops before its next side effect; the queue's
stale-lease guard ignores any late `complete`, `fail` or `defer` from this worker.
"""

import logging
import threading
from collections.abc import Callable
from types import TracebackType
from typing import Final, Self

logger = logging.getLogger(__name__)

# Two beats can be missed (a GC pause, a slow database) before the lease runs out.
HEARTBEATS_PER_LEASE: Final = 3


def heartbeat_interval_s(lease_s: float) -> float:
    return lease_s / HEARTBEATS_PER_LEASE


class LeaseKeeper:
    def __init__(self, heartbeat: Callable[[], bool], *, interval_s: float) -> None:
        self._heartbeat = heartbeat
        self._interval_s = interval_s
        self.lost = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="lease-keeper", daemon=True)

    @property
    def alive(self) -> bool:
        return self._thread.is_alive()

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._stop.set()
        self._thread.join()

    def join(self, timeout_s: float) -> None:
        self._thread.join(timeout_s)

    def _run(self) -> None:
        while not self._stop.wait(self._interval_s):
            try:
                held = self._heartbeat()
            except Exception:
                # Can't confirm the lease, so assume it's gone: writing as if we still held
                # it could duplicate another worker's result.
                logger.warning("Lease heartbeat failed; treating the lease as lost", exc_info=True)
                held = False
            if not held:
                self.lost.set()
                return
