"""Every POST a dispatcher session can make demands `Content-Type: application/json`.

A cross-site page can send a POST without a CORS preflight only with no `Content-Type`
(a `fetch` with `mode: 'no-cors'` and a Blob body) or with a `text/plain`, form or
multipart one. FastAPI parses a body with no `Content-Type` as JSON, so without the
`require_json_body` check such a request would reach the action with the dispatcher's
cookie attached; only `SameSite=Lax` would stop it, and that doesn't cover sibling
subdomains. Each guarded route answers 415 and changes nothing. The anonymous multipart
report intake is the one POST left out.
"""

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import SESSION_COOKIE_NAME
from app.config import Settings, get_settings
from app.db.session import get_session, get_session_factory
from app.domain.enums import EventKind, IncidentStatus
from app.main import API_PREFIX
from app.models.incidents import Incident, IncidentEvent
from app.security.session_token import SessionTokens
from tests.merge.helpers import (
    TOWN,
    count_rows,
    incident_row,
    make_manager,
    metres_east,
    place_report,
    unit_vector,
)

SECRET = "c" * 32
PASSWORD = "pw"
BASE = unit_vector(88)

LOGIN = f"{API_PREFIX}/auth/login"
LOGOUT = f"{API_PREFIX}/auth/logout"
SPLIT = f"{API_PREFIX}/incident/split"
UNDO = f"{API_PREFIX}/incident/undo-merge"
CLOSE = f"{API_PREFIX}/incident/close"
REOPEN = f"{API_PREFIX}/incident/reopen"
LIST = f"{API_PREFIX}/incidents/list"
MAP = f"{API_PREFIX}/incidents/map"
GUARDED = (LOGIN, LOGOUT, SPLIT, UNDO, CLOSE, REOPEN, LIST, MAP)
# The anonymous report form posts multipart; it has its own rules (Feature 2).
NOT_JSON = frozenset({f"{API_PREFIX}/reports"})

NON_JSON_TYPES = [
    None,
    "text/plain",
    "application/x-www-form-urlencoded",
    "multipart/form-data; boundary=x",
]


def _app(session_factory: sessionmaker[Session]) -> FastAPI:
    from app.main import create_app

    settings = Settings(
        _env_file=None,
        dispatcher_password=SecretStr(PASSWORD),
        session_secret=SecretStr(SECRET),
    )
    app = create_app()

    def override_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_settings] = lambda: settings
    return app


def _signed_in(app: FastAPI) -> TestClient:
    client = TestClient(app)
    tokens = SessionTokens(secret=SECRET, ttl=timedelta(hours=12))
    client.cookies.set(SESSION_COOKIE_NAME, tokens.sign("Sam", datetime.now(UTC)))
    return client


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> TestClient:
    return _signed_in(_app(session_factory))


def _merged_pair(session: Session) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """One incident of two reports; returns its id, the joining report and the merge event."""
    merge, _ = make_manager()
    placed = [
        place_report(session, merge, at=metres_east(TOWN, m), embedding=BASE) for m in (0, 20)
    ]
    session.commit()
    incident_id = placed[0].incident_id
    assert placed[1].incident_id == incident_id
    event_id = session.scalars(
        select(IncidentEvent.id).where(
            IncidentEvent.kind == EventKind.MERGE.value,
            IncidentEvent.evidence["report_id"].astext == str(placed[1].report_id),
        )
    ).one()
    return incident_id, placed[1].report_id, event_id


def _valid_body(session: Session, path: str) -> dict[str, Any]:
    """A body each route accepts when sent as JSON, so a 415 is only the Content-Type."""
    if path == LOGIN:
        return {"password": PASSWORD, "display_name": "Sam"}
    if path in (LOGOUT, LIST, MAP):
        return {}
    incident_id, report_id, event_id = _merged_pair(session)
    if path == REOPEN:
        session.execute(
            update(Incident)
            .where(Incident.id == incident_id)
            .values(status=IncidentStatus.CLOSED, closed_reason="resolved")
        )
        session.commit()
    version = incident_row(session, incident_id).version
    bodies: dict[str, dict[str, Any]] = {
        SPLIT: {"report_ids": [str(report_id)]},
        UNDO: {"event_id": str(event_id)},
        CLOSE: {"reason": "resolved"},
        REOPEN: {},
    }
    return {"incident_id": str(incident_id), "expected_version": version, **bodies[path]}


def _post(client: TestClient, path: str, body: dict[str, Any], content_type: str | None) -> Any:
    headers = {} if content_type is None else {"Content-Type": content_type}
    response = client.post(path, content=json.dumps(body), headers=headers)
    if content_type is None:
        assert "content-type" not in response.request.headers
    return response


@pytest.mark.parametrize("path", GUARDED)
@pytest.mark.parametrize("content_type", NON_JSON_TYPES, ids=lambda t: t or "no_header")
def test_a_post_without_a_json_content_type_is_415_and_changes_nothing(
    client: TestClient, session: Session, path: str, content_type: str | None
) -> None:
    body = _valid_body(session, path)
    before = count_rows(session)

    response = _post(client, path, body, content_type)

    assert response.status_code == HTTPStatus.UNSUPPORTED_MEDIA_TYPE, response.text
    assert response.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"
    assert "set-cookie" not in response.headers
    session.expire_all()
    assert count_rows(session) == before


@pytest.mark.parametrize("path", GUARDED)
@pytest.mark.parametrize("content_type", ["application/json", "Application/JSON; charset=utf-8"])
def test_the_same_body_as_json_is_accepted(
    client: TestClient, session: Session, path: str, content_type: str
) -> None:
    response = _post(client, path, _valid_body(session, path), content_type)

    assert response.status_code in (HTTPStatus.OK, HTTPStatus.NO_CONTENT), response.text


def test_every_post_route_but_the_report_form_demands_json(
    session_factory: sessionmaker[Session],
) -> None:
    """A new dispatcher POST that forgets `require_json_body` fails here."""
    app = _app(session_factory)
    client = _signed_in(app)
    posts = _post_routes(app)

    assert set(GUARDED) <= set(posts)
    unguarded = [
        (path, status)
        for path in posts
        if path not in NOT_JSON
        and (status := _post(client, path, {}, None).status_code)
        != HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    ]
    assert unguarded == []


def _post_routes(app: FastAPI) -> list[str]:
    # The OpenAPI schema, as in tests/test_dispatcher_auth_guard.py: `app.routes` hides
    # the included routers.
    app.openapi_schema = None
    paths: dict[str, dict[str, object]] = app.openapi()["paths"]
    return sorted(path for path, ops in paths.items() if "post" in ops)
