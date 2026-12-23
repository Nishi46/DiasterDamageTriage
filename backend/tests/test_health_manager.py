from collections.abc import Mapping, Sequence

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.extensions import REQUIRED_EXTENSIONS
from app.domain.health import (
    COMPONENT_OK,
    COMPONENT_UNREACHABLE,
    EXTENSION_MISSING,
    EXTENSION_UNKNOWN,
    HealthReport,
    HealthStatus,
)
from app.managers.health_manager import HealthManager
from app.repositories.system_repository import SystemRepository

NONEXISTENT_EXTENSION = "pg_extension_that_does_not_exist"
QUEUE_COUNTS = {"pending": 1, "processing": 2, "done": 3, "failed": 4}


class FakeSystemRepository:
    def __init__(self, versions: Mapping[str, str], *, reachable: bool = True) -> None:
        self._versions = dict(versions)
        self._reachable = reachable

    def ping(self) -> None:
        if not self._reachable:
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    def installed_extension_versions(self, names: Sequence[str]) -> dict[str, str]:
        return {name: self._versions[name] for name in names if name in self._versions}


def _queue_stats() -> dict[str, int]:
    return dict(QUEUE_COUNTS)


def _failing_queue_stats() -> dict[str, int]:
    raise AssertionError("queue stats must not be read when the database is down")


def _dropped_queue_stats() -> dict[str, int]:
    raise OperationalError("SELECT status, count(*)", {}, Exception("server closed the connection"))


ALL_INSTALLED = {"uuid-ossp": "1.1", "postgis": "3.4.2", "vector": "0.7.4"}


def test_everything_healthy_is_ok() -> None:
    manager = HealthManager(
        system_repository=FakeSystemRepository(ALL_INSTALLED),
        queue_stats=_queue_stats,
        required_extensions=REQUIRED_EXTENSIONS,
    )

    result = manager.check()

    assert result.status is HealthStatus.OK
    assert result.database == COMPONENT_OK
    assert result.extensions == ALL_INSTALLED
    assert result.queue == QUEUE_COUNTS


def test_missing_extension_is_degraded_and_named() -> None:
    installed = {"uuid-ossp": "1.1", "postgis": "3.4.2"}
    manager = HealthManager(
        system_repository=FakeSystemRepository(installed),
        queue_stats=_queue_stats,
        required_extensions=REQUIRED_EXTENSIONS,
    )

    result = manager.check()

    assert result.status is HealthStatus.DEGRADED
    assert result.database == COMPONENT_OK
    assert result.extensions["vector"] == EXTENSION_MISSING
    assert result.extensions["postgis"] == "3.4.2"
    assert result.queue == QUEUE_COUNTS


def test_unreachable_database_is_degraded_without_touching_the_queue() -> None:
    manager = HealthManager(
        system_repository=FakeSystemRepository(ALL_INSTALLED, reachable=False),
        queue_stats=_failing_queue_stats,
        required_extensions=REQUIRED_EXTENSIONS,
    )

    result = manager.check()

    assert result.status is HealthStatus.DEGRADED
    assert result.database == COMPONENT_UNREACHABLE
    assert result.extensions == {name: EXTENSION_UNKNOWN for name in REQUIRED_EXTENSIONS}
    assert result.queue == {}


def test_database_dropping_during_queue_stats_is_degraded() -> None:
    manager = HealthManager(
        system_repository=FakeSystemRepository(ALL_INSTALLED),
        queue_stats=_dropped_queue_stats,
        required_extensions=REQUIRED_EXTENSIONS,
    )

    result = manager.check()

    assert result.status is HealthStatus.DEGRADED
    assert result.database == COMPONENT_UNREACHABLE
    assert result.extensions == {name: EXTENSION_UNKNOWN for name in REQUIRED_EXTENSIONS}
    assert result.queue == {}


def test_database_dropping_during_extension_lookup_is_degraded() -> None:
    class DropsAfterPing(FakeSystemRepository):
        def installed_extension_versions(self, names: Sequence[str]) -> dict[str, str]:
            raise OperationalError("SELECT extversion", {}, Exception("connection reset"))

    manager = HealthManager(
        system_repository=DropsAfterPing(ALL_INSTALLED),
        queue_stats=_failing_queue_stats,
        required_extensions=REQUIRED_EXTENSIONS,
    )

    result = manager.check()

    assert result.status is HealthStatus.DEGRADED
    assert result.database == COMPONENT_UNREACHABLE


def test_manager_returns_its_own_result_type_not_the_api_schema() -> None:
    manager = HealthManager(
        system_repository=FakeSystemRepository(ALL_INSTALLED),
        queue_stats=_queue_stats,
        required_extensions=REQUIRED_EXTENSIONS,
    )

    assert isinstance(manager.check(), HealthReport)


@pytest.mark.usefixtures("db_engine")
def test_system_repository_reports_installed_versions(session: Session) -> None:
    repository = SystemRepository(session)

    repository.ping()
    versions = repository.installed_extension_versions(
        [*REQUIRED_EXTENSIONS, NONEXISTENT_EXTENSION]
    )

    assert set(versions) == set(REQUIRED_EXTENSIONS)
    assert all(versions[name] for name in REQUIRED_EXTENSIONS)


def test_manager_with_real_repository_names_a_missing_extension(session: Session) -> None:
    manager = HealthManager(
        system_repository=SystemRepository(session),
        queue_stats=_queue_stats,
        required_extensions=(*REQUIRED_EXTENSIONS, NONEXISTENT_EXTENSION),
    )

    result = manager.check()

    assert result.status is HealthStatus.DEGRADED
    assert result.extensions[NONEXISTENT_EXTENSION] == EXTENSION_MISSING
    assert all(result.extensions[name] != EXTENSION_MISSING for name in REQUIRED_EXTENSIONS)
