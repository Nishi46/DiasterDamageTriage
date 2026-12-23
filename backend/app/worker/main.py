"""Worker process: `python -m app.worker.main`.

Claims jobs on the configured topic and runs each on a thread pool of
`WORKER_CONCURRENCY` threads. Each poll claims only as many jobs as there are free
threads, so a claimed job never waits behind another while its lease runs out. SIGTERM
or SIGINT stops polling; jobs already running get up to `QUEUE_LEASE_S` to finish.

`Worker` doesn't need the main thread, so Feature 11 can run it inside the API process.
"""

import logging
import signal
import threading
from collections.abc import Mapping
from concurrent.futures import Future, ThreadPoolExecutor, wait
from types import FrameType
from typing import Protocol

from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings, WorkerSettingsError, check_worker_settings, get_settings
from app.queue.base import Job, Queue

logger = logging.getLogger(__name__)

# Exit status for a settings problem, so `restart: on-failure:3` gives up quickly.
EXIT_SETTINGS_ERROR = 2
LOG_FORMAT = "%(asctime)s %(levelname)s %(threadName)s %(name)s %(message)s"


class JobHandler(Protocol):
    def handle(self, job: Job) -> None:
        """Handle one job, making the queue call that settles it."""
        ...


class Worker:
    def __init__(
        self, queue: Queue, handlers: Mapping[str, JobHandler], settings: Settings
    ) -> None:
        handler = handlers.get(settings.worker_topic)
        if handler is None:
            raise WorkerSettingsError(
                f"WORKER_TOPIC={settings.worker_topic!r} has no handler; "
                f"handled topics: {', '.join(sorted(handlers))}"
            )
        self._queue = queue
        self._handler = handler
        self._settings = settings
        self._stop = threading.Event()
        # Set by stop() and whenever a job finishes, so the loop polls as soon as a slot frees.
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._in_flight: set[Future[None]] = set()
        self._pool = ThreadPoolExecutor(
            max_workers=settings.worker_concurrency, thread_name_prefix="job"
        )

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    @property
    def in_flight(self) -> int:
        with self._lock:
            return len(self._in_flight)

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def run_once(self) -> int:
        """Claim as many jobs as there are free threads and start them. Returns the count."""
        free = self._settings.worker_concurrency - self.in_flight
        if free <= 0:
            return 0
        settings = self._settings
        jobs = self._queue.claim(settings.worker_topic, settings.worker_id, free)
        for job in jobs:
            logger.info("Claimed job %s (attempt %d of %d)", job.id, job.attempts, job.max_attempts)
            future = self._pool.submit(self._handle, job)
            with self._lock:
                self._in_flight.add(future)
            future.add_done_callback(self._finished)
        return len(jobs)

    def drain(self, timeout_s: float) -> bool:
        """Wait for the jobs already running. Returns False if some are still running."""
        with self._lock:
            pending = set(self._in_flight)
        _, not_done = wait(pending, timeout=timeout_s)
        return not not_done

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def run(self) -> None:
        settings = self._settings
        logger.info(
            "Worker %s polling topic %s every %ss with %d threads",
            settings.worker_id,
            settings.worker_topic,
            settings.queue_poll_interval_s,
            settings.worker_concurrency,
        )
        try:
            while not self._stop.is_set():
                try:
                    self.run_once()
                except SQLAlchemyError:
                    # A database blip shouldn't kill the worker; the next poll retries.
                    logger.exception("Poll failed; retrying after the poll interval")
                self._wake.wait(settings.queue_poll_interval_s)
                self._wake.clear()
        finally:
            if not self.drain(timeout_s=settings.queue_lease_s):
                # Their leases expire and another worker reclaims them; processing is
                # idempotent by report, so a re-run writes nothing twice.
                logger.warning("Stopping with %d jobs still running", self.in_flight)
            self.close()
        logger.info("Worker %s stopped", settings.worker_id)

    def _handle(self, job: Job) -> None:
        try:
            self._handler.handle(job)
        except Exception:
            # Handlers settle their own failures; this only catches a broken queue call.
            # The job's lease expires and it is retried.
            logger.exception("Handler crashed on job %s", job.id)

    def _finished(self, future: Future[None]) -> None:
        with self._lock:
            self._in_flight.discard(future)
        self._wake.set()


def install_signal_handlers(worker: Worker) -> None:
    def handle(signum: int, frame: FrameType | None) -> None:
        logger.info(
            "Received %s; stopping after the jobs in flight finish", signal.Signals(signum).name
        )
        worker.stop()

    signal.signal(signal.SIGTERM, handle)
    signal.signal(signal.SIGINT, handle)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    # Imported here because wiring imports Worker from this module.
    from app.worker.wiring import build_worker

    settings = get_settings()
    try:
        check_worker_settings(settings)
        worker = build_worker(settings)
    except WorkerSettingsError as err:
        logger.error("Worker can't start: %s", err)
        raise SystemExit(EXIT_SETTINGS_ERROR) from err
    install_signal_handlers(worker)
    worker.run()


if __name__ == "__main__":
    main()
