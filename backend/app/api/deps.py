from collections.abc import Sequence
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.extensions import REQUIRED_EXTENSIONS
from app.db.session import get_session, get_session_factory
from app.managers.health_manager import HealthManager, QueueStats
from app.queue.base import Queue
from app.queue.postgres import PostgresQueue
from app.repositories.system_repository import SystemRepository

SessionDep = Annotated[Session, Depends(get_session)]


def get_required_extensions() -> Sequence[str]:
    return REQUIRED_EXTENSIONS


def get_queue(
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Queue:
    # PostgresQueue holds no state beyond these two references, so building it per request is free.
    return PostgresQueue(session_factory, settings)


def get_queue_stats(queue: Annotated[Queue, Depends(get_queue)]) -> QueueStats:
    return queue.stats


def get_health_manager(
    session: SessionDep,
    queue_stats: Annotated[QueueStats, Depends(get_queue_stats)],
    required_extensions: Annotated[Sequence[str], Depends(get_required_extensions)],
) -> HealthManager:
    return HealthManager(
        system_repository=SystemRepository(session),
        queue_stats=queue_stats,
        required_extensions=required_extensions,
    )
