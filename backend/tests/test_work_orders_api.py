"""The work order endpoints over HTTP (Feature 8, task 21)."""

import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import SESSION_COOKIE_NAME, get_description_writer
from app.config import Settings, get_settings
from app.db.session import get_session
from app.security.session_token import SessionTokens
from tests.extraction.fakes import FakeVisionModel
from tests.work_order_helpers import bump_incident, make_writer, seed_open, work_order_events

SECRET = "w" * 32
BASE = "/api/v1/work-order"
Z_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None, dispatcher_password=SecretStr("pw"), session_secret=SecretStr(SECRET)
    )


@pytest.fixture
def anonymous(session_factory: sessionmaker[Session], settings: Settings) -> TestClient:
    from app.main import create_app

    app = create_app(settings)

    def override_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_description_writer] = lambda: make_writer(None)
    return TestClient(app)


@pytest.fixture
def client(anonymous: TestClient) -> TestClient:
    tokens = SessionTokens(secret=SECRET, ttl=timedelta(hours=12))
    anonymous.cookies.set(SESSION_COOKIE_NAME, tokens.sign("Sam", datetime.now(UTC)))
    return anonymous


def _draft(client: TestClient, incident_id: uuid.UUID) -> dict[str, Any]:
    response = client.post(f"{BASE}/draft", json={"incident_id": str(incident_id)})
    assert response.status_code == HTTPStatus.OK, response.text
    body: dict[str, Any] = response.json()
    return body


ENDPOINTS = [
    ("post", "/draft"),
    ("get", ""),
    ("post", "/update"),
    ("post", "/refresh"),
    ("post", "/approve"),
    ("post", "/reject"),
]


@pytest.mark.parametrize(("method", "path"), ENDPOINTS)
def test_no_cookie_is_401(anonymous: TestClient, method: str, path: str) -> None:
    if method == "get":
        response = anonymous.get(BASE, params={"id": str(uuid.uuid4())})
    else:
        response = anonymous.post(f"{BASE}{path}", json={})

    assert response.status_code == HTTPStatus.UNAUTHORIZED


@pytest.mark.parametrize("path", [p for m, p in ENDPOINTS if m == "post"])
def test_a_form_post_is_415(client: TestClient, path: str) -> None:
    response = client.post(f"{BASE}{path}", data={"incident_id": "x"})

    assert response.status_code == HTTPStatus.UNSUPPORTED_MEDIA_TYPE


def test_draft_read_update_approve(session: Session, client: TestClient) -> None:
    incident_id = seed_open(session)

    drafted = _draft(client, incident_id)
    order = drafted["work_order"]
    assert drafted["created"] is True
    assert order["status"] == "draft"
    assert order["version"] == 0
    assert order["is_stale"] is False
    assert order["stale_reason"] is None
    assert order["description_source"] == "template"
    assert Z_TIMESTAMP.match(order["drafted_at"])
    assert set(order["location"]) == {"lat", "lon"}
    assert drafted["incident"]["id"] == str(incident_id)
    assert {"value": "tree_crew", "label": "Tree crew"} in drafted["crew_options"]
    assert work_order_events(session, incident_id)[0].evidence["actor_name"] == "Sam"

    again = _draft(client, incident_id)
    assert again["created"] is False
    assert again["work_order"]["id"] == order["id"]

    read = client.get(BASE, params={"id": order["id"]}).json()
    assert read["work_order"] == order
    assert "created" not in read

    updated = client.post(
        f"{BASE}/update", json={"id": order["id"], "version": 0, "title": "Oak on Maple"}
    ).json()
    assert updated["work_order"]["title"] == "Oak on Maple"
    assert updated["work_order"]["edited_fields"] == ["title"]

    approved = client.post(f"{BASE}/approve", json={"id": order["id"], "version": 1})
    assert approved.status_code == HTTPStatus.OK
    assert approved.json()["work_order"]["status"] == "approved"
    assert approved.json()["work_order"]["decided_by"] == "Sam"


def test_the_llm_description_over_http(session: Session, client: TestClient) -> None:
    incident_id = seed_open(session)
    model = FakeVisionModel([{"description": "A tree is down on Maple."}], model_name="g")
    client.app.dependency_overrides[get_description_writer] = lambda: make_writer(model)  # type: ignore[attr-defined]

    order = _draft(client, incident_id)["work_order"]

    assert order["description_source"] == "llm"
    assert order["description"] == "A tree is down on Maple."


def test_stale_approve_is_409_with_reason(session: Session, client: TestClient) -> None:
    incident_id = seed_open(session)
    order = _draft(client, incident_id)["work_order"]
    bump_incident(session, incident_id)

    read = client.get(BASE, params={"id": order["id"]}).json()
    assert read["work_order"]["is_stale"] is True
    assert read["work_order"]["stale_reason"] == "INCIDENT_CHANGED"
    response = client.post(f"{BASE}/approve", json={"id": order["id"], "version": 0})

    assert response.status_code == HTTPStatus.CONFLICT
    error = response.json()["error"]
    assert error["code"] == "WORK_ORDER_STALE"
    assert error["details"] == [{"field": "stale_reason", "message": "INCIDENT_CHANGED"}]

    refreshed = client.post(f"{BASE}/refresh", json={"id": order["id"], "version": 0}).json()
    assert refreshed["work_order"]["is_stale"] is False
    assert set(refreshed["changes"]) == {"updated", "kept"}


def test_reject_needs_a_reason(session: Session, client: TestClient) -> None:
    incident_id = seed_open(session)
    order = _draft(client, incident_id)["work_order"]

    missing = client.post(f"{BASE}/reject", json={"id": order["id"], "version": 0, "reason": " "})
    assert missing.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert missing.json()["error"]["code"] == "VALIDATION_ERROR"

    rejected = client.post(
        f"{BASE}/reject", json={"id": order["id"], "version": 0, "reason": "Duplicate"}
    ).json()
    assert rejected["work_order"]["status"] == "rejected"
    assert rejected["work_order"]["rejection_reason"] == "Duplicate"

    twice = client.post(f"{BASE}/reject", json={"id": order["id"], "version": 1, "reason": "x"})
    assert twice.status_code == HTTPStatus.CONFLICT
    assert twice.json()["error"]["code"] == "WORK_ORDER_NOT_DRAFT"


@pytest.mark.parametrize(
    "body",
    [
        {"version": 0, "title": ""},
        {"version": 0, "title": None},
        {"version": 0, "sent_at": "now"},
        {"version": 0, "equipment": ["a"] * 21},
        {"version": -1},
    ],
)
def test_bad_updates_are_422(session: Session, client: TestClient, body: dict[str, Any]) -> None:
    order = _draft(client, seed_open(session))["work_order"]

    response = client.post(f"{BASE}/update", json={"id": order["id"], **body})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_unknown_crew_is_422(session: Session, client: TestClient) -> None:
    order = _draft(client, seed_open(session))["work_order"]

    response = client.post(
        f"{BASE}/update", json={"id": order["id"], "version": 0, "crew_type": "boat_crew"}
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()["error"]["details"][0]["field"] == "crew_type"


def test_missing_ids_are_404(client: TestClient) -> None:
    missing = str(uuid.uuid4())

    order = client.get(BASE, params={"id": missing})
    incident = client.post(f"{BASE}/draft", json={"incident_id": missing})

    assert order.json()["error"]["code"] == "WORK_ORDER_NOT_FOUND"
    assert order.status_code == HTTPStatus.NOT_FOUND
    assert incident.json()["error"]["code"] == "INCIDENT_NOT_FOUND"


def test_the_incident_page_shows_the_summary(session: Session, client: TestClient) -> None:
    incident_id = seed_open(session)
    order = _draft(client, incident_id)["work_order"]

    detail = client.get("/api/v1/incident", params={"id": str(incident_id)}).json()

    assert detail["work_order"]["id"] == order["id"]
    assert detail["work_order"]["status"] == "draft"
    assert detail["work_order"]["can_draft"] is False
