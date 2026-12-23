import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import JobStatus
from app.queue.postgres import PostgresQueue

TOPIC = "extract_report"


@pytest.fixture
def queue(session_factory: sessionmaker[Session]) -> PostgresQueue:
    return PostgresQueue(session_factory, Settings(_env_file=None, queue_max_attempts=1))


def test_empty_queue_reports_every_status_as_zero(queue: PostgresQueue) -> None:
    assert queue.stats() == {status.value: 0 for status in JobStatus}


def test_counts_each_status_across_topics(
    queue: PostgresQueue, session_factory: sessionmaker[Session]
) -> None:
    with session_factory() as session:
        ids = [queue.enqueue(session, TOPIC, {}, f"k{n}") for n in range(6)]
        queue.enqueue(session, "other_topic", {}, "k0")
        session.commit()
    claimed = [job.id for job in queue.claim(TOPIC, "worker-a", limit=4)]
    queue.complete(claimed[0], "worker-a")
    queue.complete(claimed[1], "worker-a")
    queue.fail(claimed[2], "worker-a", "boom")

    stats = queue.stats()

    assert len(ids) == 6
    assert stats == {"pending": 3, "processing": 1, "done": 2, "failed": 1}
