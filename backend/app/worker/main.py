"""Worker process: `python -m app.worker.main`.

A stub until Feature 3 adds the extraction handler. It claims jobs on the
configured topic and fails each one with NO_HANDLER, so the queue's retry and
give-up paths run end to end. SIGTERM or SIGINT stops it after the current
iteration.
"""

import logging
import signal
import threading
from types import FrameType

from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings, get_settings
from app.db.session import get_session_factory
from app.queue.base import Queue
from app.queue.postgres import PostgresQueue

logger = logging.getLogger(__name__)

NO_HANDLER_ERROR = "NO_HANDLER"
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


class Worker:
    def __init__(self, queue: Queue, settings: Settings) -> None:
        self._queue = queue
        self._settings = settings
        self._stop = threading.Event()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def stop(self) -> None:
        self._stop.set()

    def run_once(self) -> int:
        """Claim one batch and handle it. Returns how many jobs were claimed."""
        settings = self._settings
        jobs = self._queue.claim(
            settings.worker_topic, settings.worker_id, settings.worker_batch_size
        )
        for job in jobs:
            logger.info(
                "Claimed job %s (topic=%s, attempt %d of %d); no handler yet",
                job.id,
                job.topic,
                job.attempts,
                job.max_attempts,
            )
            self._queue.fail(job.id, settings.worker_id, NO_HANDLER_ERROR)
        return len(jobs)

    def run(self) -> None:
        settings = self._settings
        logger.info(
            "Worker %s polling topic %s every %ss (batch size %d)",
            settings.worker_id,
            settings.worker_topic,
            settings.queue_poll_interval_s,
            settings.worker_batch_size,
        )
        while not self._stop.is_set():
            try:
                self.run_once()
            except SQLAlchemyError:
                # A database blip shouldn't kill the worker; the next poll retries.
                logger.exception("Poll failed; retrying after the poll interval")
            # Event.wait returns as soon as stop() is called, so shutdown never waits a full poll.
            self._stop.wait(settings.queue_poll_interval_s)
        logger.info("Worker %s stopped", settings.worker_id)


def install_signal_handlers(worker: Worker) -> None:
    def handle(signum: int, frame: FrameType | None) -> None:
        logger.info(
            "Received %s; stopping after the current iteration", signal.Signals(signum).name
        )
        worker.stop()

    signal.signal(signal.SIGTERM, handle)
    signal.signal(signal.SIGINT, handle)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    settings = get_settings()
    worker = Worker(PostgresQueue(get_session_factory(), settings), settings)
    install_signal_handlers(worker)
    worker.run()


if __name__ == "__main__":
    main()
