from collections.abc import Iterator
from http import HTTPStatus

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_queue_stats, get_required_extensions
from app.config import get_settings
from app.db.extensions import REQUIRED_EXTENSIONS
from app.db.session import get_session, get_session_factory, make_engine, make_session_factory
from app.domain.enums import JobStatus
from app.queue.postgres import PostgresQueue

HEALTH_PATH = "/api/v1/health"
NONEXISTENT_EXTENSION = "pg_extension_that_does_not_exist"
# Port 1 (tcpmux) is reserved and never has Postgres behind it, so connecting fails fast.
UNREACHABLE_PORT = 1
CONNECT_TIMEOUT_S = 2
FAKE_QUEUE_COUNTS = {"pending": 3, "processing": 1, "done": 12, "failed": 0}


def _client(app: FastAPI, factory: sessionmaker[Session]) -> TestClient:
    def override_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_session_factory] = lambda: factory
    return TestClient(app)


@pytest.fixture
def app() -> FastAPI:
    from app.main import create_app

    return create_app()


@pytest.fixture
def broken_engine(test_database_url: str) -> Iterator[Engine]:
    url = make_url(test_database_url).set(
        port=UNREACHABLE_PORT, query={"connect_timeout": str(CONNECT_TIMEOUT_S)}
    )
    engine = make_engine(url.render_as_string(hide_password=False))
    yield engine
    engine.dispose()


def test_healthy_returns_200_with_versions_and_queue_counts(
    app: FastAPI, session_factory: sessionmaker[Session]
) -> None:
    app.dependency_overrides[get_queue_stats] = lambda: lambda: dict(FAKE_QUEUE_COUNTS)
    client = _client(app, session_factory)

    response = client.get(HEALTH_PATH)

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert set(body["extensions"]) == set(REQUIRED_EXTENSIONS)
    assert all(isinstance(v, str) and v for v in body["extensions"].values())
    assert body["queue"] == FAKE_QUEUE_COUNTS


def test_queue_counts_come_from_the_real_queue(
    app: FastAPI, session_factory: sessionmaker[Session]
) -> None:
    queue = PostgresQueue(session_factory, get_settings())
    with session_factory() as session:
        queue.enqueue(session, "extract_report", {"report_id": "r1"}, dedupe_key="r1")
        queue.enqueue(session, "extract_report", {"report_id": "r2"}, dedupe_key="r2")
        session.commit()
    client = _client(app, session_factory)

    body = client.get(HEALTH_PATH).json()

    expected = {status.value: 0 for status in JobStatus} | {JobStatus.PENDING.value: 2}
    assert body["queue"] == expected


def test_missing_extension_returns_503_naming_it(
    app: FastAPI, session_factory: sessionmaker[Session]
) -> None:
    app.dependency_overrides[get_required_extensions] = lambda: (
        *REQUIRED_EXTENSIONS,
        NONEXISTENT_EXTENSION,
    )
    client = _client(app, session_factory)

    response = client.get(HEALTH_PATH)

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database"] == "ok"
    assert body["extensions"][NONEXISTENT_EXTENSION] == "missing"


def test_unreachable_database_returns_503(app: FastAPI, broken_engine: Engine) -> None:
    client = _client(app, make_session_factory(broken_engine))

    response = client.get(HEALTH_PATH)

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database"] == "unreachable"
    assert body["queue"] == {}


def test_queue_stats_failure_after_ping_returns_503_not_500(
    app: FastAPI, session_factory: sessionmaker[Session]
) -> None:
    def dropped() -> dict[str, int]:
        raise OperationalError("SELECT status", {}, Exception("server closed the connection"))

    app.dependency_overrides[get_queue_stats] = lambda: dropped
    client = _client(app, session_factory)

    response = client.get(HEALTH_PATH)

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert response.json() == {
        "status": "degraded",
        "database": "unreachable",
        "extensions": {name: "unknown" for name in REQUIRED_EXTENSIONS},
        "queue": {},
    }
