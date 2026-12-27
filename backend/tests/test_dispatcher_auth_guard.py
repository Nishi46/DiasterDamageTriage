"""Every `/api/v1` route needs the dispatcher cookie unless it's on the public allowlist.

A new dispatcher route that forgets `require_dispatcher` fails here. Adding a public
route means adding it to PUBLIC_ROUTES on purpose.
"""

from collections.abc import Iterator
from http import HTTPStatus

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import get_session, get_session_factory
from app.main import API_PREFIX

PUBLIC_ROUTES = frozenset(
    {
        ("GET", f"{API_PREFIX}/health"),
        ("POST", f"{API_PREFIX}/auth/login"),
        ("POST", f"{API_PREFIX}/auth/logout"),
        # Feature 2 (report intake): the resident side has no login.
        ("GET", f"{API_PREFIX}/config"),
        ("POST", f"{API_PREFIX}/reports"),
        ("GET", f"{API_PREFIX}/intake/check"),
        ("GET", f"{API_PREFIX}/report/status"),
    }
)
# Routes that must exist and be guarded, so the walk can't pass by finding nothing.
KNOWN_GUARDED = frozenset(
    {
        ("GET", f"{API_PREFIX}/auth/me"),
        ("POST", f"{API_PREFIX}/incidents/list"),
        ("POST", f"{API_PREFIX}/incidents/map"),
        ("GET", f"{API_PREFIX}/stream"),
        # Feature 7: the incident page and report photos.
        ("GET", f"{API_PREFIX}/incident"),
        ("POST", f"{API_PREFIX}/incident/split"),
        ("POST", f"{API_PREFIX}/incident/undo-merge"),
        ("POST", f"{API_PREFIX}/incident/close"),
        ("POST", f"{API_PREFIX}/incident/reopen"),
        ("GET", f"{API_PREFIX}/report/photo"),
        # Feature 8: work orders.
        ("GET", f"{API_PREFIX}/work-order"),
        ("POST", f"{API_PREFIX}/work-order/draft"),
        ("POST", f"{API_PREFIX}/work-order/update"),
        ("POST", f"{API_PREFIX}/work-order/refresh"),
        ("POST", f"{API_PREFIX}/work-order/approve"),
        ("POST", f"{API_PREFIX}/work-order/reject"),
    }
)


def api_routes(app: FastAPI) -> list[tuple[str, str]]:
    # Read from the OpenAPI schema: FastAPI wraps included routers in private classes, so
    # `app.routes` doesn't list them. A route hidden with include_in_schema=False would be
    # missed here, so don't hide API routes.
    app.openapi_schema = None
    paths: dict[str, dict[str, object]] = app.openapi()["paths"]
    return sorted(
        (method.upper(), path)
        for path, operations in paths.items()
        if path.startswith(f"{API_PREFIX}/")
        for method in operations
    )


def unguarded_routes(app: FastAPI) -> list[tuple[str, str, int]]:
    """Each non-public route called with no cookie; anything but 401 is a leak."""
    client = TestClient(app, raise_server_exceptions=False)
    leaks = []
    for method, path in api_routes(app):
        if (method, path) in PUBLIC_ROUTES:
            continue
        status = client.request(method, path, json={}).status_code
        if status != HTTPStatus.UNAUTHORIZED:
            leaks.append((method, path, status))
    return leaks


def _app(session_factory: sessionmaker[Session]) -> FastAPI:
    from app.main import create_app

    app = create_app()

    def override_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    return app


def test_every_dispatcher_route_requires_the_cookie(
    session_factory: sessionmaker[Session],
) -> None:
    app = _app(session_factory)

    assert set(api_routes(app)) >= KNOWN_GUARDED
    assert unguarded_routes(app) == []


def test_the_walk_catches_a_route_that_forgets_the_guard(
    session_factory: sessionmaker[Session],
) -> None:
    app = _app(session_factory)
    forgetful = APIRouter()

    @forgetful.post("/incident/forgot")
    def forgot() -> dict[str, bool]:
        return {"ok": True}

    app.include_router(forgetful, prefix=API_PREFIX)

    assert unguarded_routes(app) == [("POST", f"{API_PREFIX}/incident/forgot", 200)]


@pytest.mark.parametrize(("method", "path"), sorted(PUBLIC_ROUTES))
def test_public_routes_stay_under_the_api_prefix(method: str, path: str) -> None:
    assert method in {"GET", "POST"}
    assert path.startswith(f"{API_PREFIX}/")
