import logging
from collections.abc import Callable, Mapping, Sequence

from sqlalchemy.exc import SQLAlchemyError

from app.domain.health import (
    COMPONENT_OK,
    COMPONENT_UNREACHABLE,
    EXTENSION_MISSING,
    EXTENSION_UNKNOWN,
    HealthReport,
    HealthStatus,
)
from app.repositories.system_repository import SystemReader

logger = logging.getLogger(__name__)

QueueStats = Callable[[], Mapping[str, int]]


class HealthManager:
    def __init__(
        self,
        *,
        system_repository: SystemReader,
        queue_stats: QueueStats,
        required_extensions: Sequence[str],
    ) -> None:
        self._system = system_repository
        self._queue_stats = queue_stats
        self._required_extensions = tuple(required_extensions)

    def check(self) -> HealthReport:
        # All three reads hit the database; it can drop between any two of them.
        try:
            self._system.ping()
            installed = self._system.installed_extension_versions(self._required_extensions)
            queue = dict(self._queue_stats())
        except SQLAlchemyError:
            logger.warning("Health check: database unreachable", exc_info=True)
            return HealthReport(
                status=HealthStatus.DEGRADED,
                database=COMPONENT_UNREACHABLE,
                extensions={name: EXTENSION_UNKNOWN for name in self._required_extensions},
                queue={},
            )

        extensions = {
            name: installed.get(name, EXTENSION_MISSING) for name in self._required_extensions
        }
        missing = [name for name, version in extensions.items() if version == EXTENSION_MISSING]
        if missing:
            logger.warning("Health check: missing extensions %s", ", ".join(missing))

        return HealthReport(
            status=HealthStatus.DEGRADED if missing else HealthStatus.OK,
            database=COMPONENT_OK,
            extensions=extensions,
            queue=queue,
        )
