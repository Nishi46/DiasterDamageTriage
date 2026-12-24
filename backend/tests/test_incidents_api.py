import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import SESSION_COOKIE_NAME
from app.config import Settings, get_settings
from app.db.session import get_session
from app.domain.enums import DamageType
from app.security.session_token import SessionTokens
from tests.factories import ReportSpec, default_raw_output, seed_incident

SECRET = "i" * 32
LIST = "/api/v1/incidents/list"
MAP = "/api/v1/incidents/map"
Z_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
REASONS = [
    {"code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 30},
    {"code": "MULTIPLE_REPORTS", "label": "3 reports", "points": 15},
]


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        dispatcher_password=SecretStr("pw"),
        session_secret=SecretStr(SECRET),
        map_max_incidents=3,
    )


@pytest.fixture
def anonymous(session_factory: sessionmaker[Session], settings: Settings) -> TestClient:
    from app.main import create_app

    app = create_app()

    def override_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


@pytest.fixture
def client(anonymous: TestClient) -> TestClient:
    tokens = SessionTokens(secret=SECRET, ttl=timedelta(hours=12))
    anonymous.cookies.set(SESSION_COOKIE_NAME, tokens.sign("Sam", datetime.now(UTC)))
    return anonymous


@pytest.mark.parametrize("path", [LIST, MAP])
def test_no_cookie_is_401(anonymous: TestClient, path: str) -> None:
    response = anonymous.post(path, json={})

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize(
    "body",
    [
        {"limit": 0},
        {"limit": 201},
        {"offset": -1},
        {"filter": {"damage_types": ["bogus"]}},
        {"filter": {"statuses": ["pending"]}},
        {"filter": {"statuses": []}},
        {"filter": {"min_priority": 101}},
        {"filter": {"colour": "red"}},
        {"sort": {"priority": "desc", "created_at": "asc"}},
        {"sort": {}},
        {"sort": {"report_count": "desc"}},
        {"sort": {"priority": "sideways"}},
    ],
)
def test_invalid_list_requests_are_422(client: TestClient, body: dict[str, Any]) -> None:
    response = client.post(LIST, json=body)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_invalid_map_filter_is_422(client: TestClient) -> None:
    response = client.post(MAP, json={"filter": {"damage_types": ["bogus"]}})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


def test_list_response_shape(client: TestClient, session: Session) -> None:
    incident = seed_incident(
        session,
        priority=82,
        reasons=REASONS,
        radius_m=35.0,
        version=4,
        reports=[
            ReportSpec(extraction_raw_output=default_raw_output(summary="Oak across Main St."))
        ],
    )
    session.commit()

    response = client.post(LIST, json={})

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert set(body) == {"items", "counts", "total", "offset", "limit", "has_more"}
    assert (body["total"], body["offset"], body["limit"], body["has_more"]) == (1, 0, 50, False)
    assert body["counts"] == {
        "total": 1,
        "high": 1,
        "medium": 0,
        "low": 0,
        "not_ranked": 0,
        "not_ranked_hidden": 0,
        "may_be_emergency": 0,
    }
    item = body["items"][0]
    assert set(item) == {
        "id",
        "status",
        "damage_type",
        "priority",
        "priority_band",
        "priority_reasons",
        "priority_capped",
        "summary",
        "centroid",
        "radius_m",
        "report_count",
        "people_in_danger",
        "location_source",
        "version",
        "created_at",
        "updated_at",
    }
    assert item["id"] == str(incident.id)
    assert item["status"] == "open"
    assert item["damage_type"] == "fallen_tree"
    assert item["priority"] == 82
    assert item["priority_band"] == "high"
    assert item["priority_reasons"] == REASONS
    assert item["priority_capped"] is False
    assert item["summary"] == "Oak across Main St."
    assert item["centroid"] == {"lat": pytest.approx(37.6624), "lon": pytest.approx(-121.8747)}
    assert item["radius_m"] == 35.0
    assert item["report_count"] == 1
    assert item["people_in_danger"] is False
    assert item["location_source"] == "gps"
    assert item["version"] == 4
    assert Z_TIMESTAMP.match(item["created_at"])
    assert Z_TIMESTAMP.match(item["updated_at"])


def test_unranked_unlocated_item(client: TestClient, session: Session) -> None:
    seed_incident(session, priority=None, damage_type=None, centroid=None, radius_m=None)
    session.commit()

    item = client.post(LIST, json={}).json()["items"][0]

    assert item["priority"] is None
    assert item["priority_band"] is None
    assert item["priority_reasons"] == []
    assert item["damage_type"] is None
    assert item["centroid"] is None
    assert item["location_source"] == "none"


def test_list_filter_sort_and_paging(client: TestClient, session: Session) -> None:
    for priority in (90, 80, 70):
        seed_incident(session, priority=priority, damage_type=DamageType.FLOODING)
    seed_incident(session, priority=95, damage_type=DamageType.FALLEN_TREE)
    session.commit()

    body = client.post(
        LIST,
        json={
            "filter": {"damage_types": ["flooding", "unclassified"], "min_priority": 75},
            "sort": {"priority": "asc"},
            "offset": 1,
            "limit": 1,
        },
    ).json()

    assert [item["priority"] for item in body["items"]] == [90]
    assert (body["total"], body["has_more"]) == (2, False)


def test_map_response_shape_and_cap(client: TestClient, session: Session) -> None:
    for priority in (10, 20, 30, 40):
        seed_incident(session, priority=priority)
    seed_incident(session, priority=99, centroid=None)
    session.commit()

    response = client.post(MAP, json={"filter": {"statuses": ["open"], "min_priority": 0}})

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body["truncated"] is True
    assert [item["priority"] for item in body["items"]] == [40, 30, 20]
    item = body["items"][0]
    assert set(item) == {
        "id",
        "lat",
        "lon",
        "radius_m",
        "priority",
        "priority_band",
        "damage_type",
        "report_count",
    }
    assert item["priority_band"] == "medium"
    assert item["lat"] == pytest.approx(37.6624)
    assert item["lon"] == pytest.approx(-121.8747)


def test_map_with_empty_body_uses_defaults(client: TestClient) -> None:
    response = client.post(MAP, json={})

    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"items": [], "truncated": False}
