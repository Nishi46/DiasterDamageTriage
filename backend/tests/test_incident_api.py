"""`/api/v1/incident`: the detail read and the four dispatcher actions, through the app."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import SESSION_COOKIE_NAME
from app.config import Settings, get_settings
from app.db.session import get_session
from app.domain.enums import EventKind, IncidentStatus
from app.models.incidents import IncidentEvent
from app.security.session_token import SessionTokens
from tests.factories import seed_incident
from tests.merge.helpers import (
    TOWN,
    Placed,
    incident_row,
    make_manager,
    metres_east,
    place_report,
    unit_vector,
)

SECRET = "d" * 32
DETAIL = "/api/v1/incident"
SPLIT = "/api/v1/incident/split"
UNDO = "/api/v1/incident/undo-merge"
CLOSE = "/api/v1/incident/close"
REOPEN = "/api/v1/incident/reopen"
T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
BASE = unit_vector(77)


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> TestClient:
    from app.main import create_app

    settings = Settings(
        _env_file=None, dispatcher_password=SecretStr("pw"), session_secret=SecretStr(SECRET)
    )
    app = create_app()

    def override_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)
    tokens = SessionTokens(secret=SECRET, ttl=timedelta(hours=12))
    client.cookies.set(SESSION_COOKIE_NAME, tokens.sign("Sam", datetime.now(UTC)))
    return client


def _three(session: Session) -> list[Placed]:
    merge, _ = make_manager()
    placed = []
    for metres in (0, 20, 40):
        placed.append(
            place_report(
                session,
                merge,
                at=metres_east(TOWN, metres),
                embedding=BASE,
                received_at=T0 + timedelta(minutes=metres),
            )
        )
        session.commit()
    assert len({p.incident_id for p in placed}) == 1
    return placed


def _version(session: Session, incident_id: uuid.UUID) -> int:
    session.expire_all()
    return incident_row(session, incident_id).version


def _error(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body: dict[str, Any] = response.json()["error"]
    assert body["code"] == code
    assert body["status"] == status
    assert isinstance(body["message"], str)
    assert isinstance(body["details"], list)
    return body


# GET /incident


def test_detail_happy_path(client: TestClient, session: Session) -> None:
    placed = _three(session)

    response = client.get(DETAIL, params={"id": str(placed[0].incident_id)})

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body["id"] == str(placed[0].incident_id)
    assert body["redirected_from"] is None
    assert [r["id"] for r in body["reports"]] == [str(p.report_id) for p in placed]
    assert body["reports"][1]["merge_evidence"]["matched_report_id"] is not None
    assert body["work_order"] is None
    assert any(h["can_undo"] for h in body["history"])


def test_detail_redirects_a_merged_incident(client: TestClient, session: Session) -> None:
    survivor = seed_incident(session)
    merged = seed_incident(session, status=IncidentStatus.MERGED, merged_into_id=survivor.id)
    session.commit()

    body = client.get(DETAIL, params={"id": str(merged.id)}).json()

    assert body["id"] == str(survivor.id)
    assert body["redirected_from"] == str(merged.id)


def test_detail_unknown_is_404(client: TestClient) -> None:
    _error(
        client.get(DETAIL, params={"id": str(uuid.uuid4())}),
        HTTPStatus.NOT_FOUND,
        "INCIDENT_NOT_FOUND",
    )


@pytest.mark.parametrize("params", [{"id": "nope"}, {}], ids=["bad_id", "missing_id"])
def test_detail_bad_id_is_422(client: TestClient, params: dict[str, str]) -> None:
    _error(client.get(DETAIL, params=params), HTTPStatus.UNPROCESSABLE_ENTITY, "VALIDATION_ERROR")


# POST /incident/split


def test_split_200(client: TestClient, session: Session) -> None:
    placed = _three(session)
    source = placed[0].incident_id

    response = client.post(
        SPLIT,
        json={
            "incident_id": str(source),
            "report_ids": [str(placed[2].report_id)],
            "expected_version": _version(session, source),
        },
    )

    assert response.status_code == HTTPStatus.OK, response.text
    body = response.json()
    assert body["source"]["id"] == str(source)
    assert body["source"]["report_count"] == 2
    assert body["created"]["version"] == 1
    assert body["merge_blocks_created"] == 2
    split = session.scalars(
        select(IncidentEvent).where(IncidentEvent.kind == EventKind.SPLIT.value)
    ).one()
    # The name comes from the session cookie.
    assert split.evidence["actor_name"] == "Sam"


def test_split_stale_version_is_409(client: TestClient, session: Session) -> None:
    placed = _three(session)
    source = placed[0].incident_id
    current = _version(session, source)

    body = _error(
        client.post(
            SPLIT,
            json={
                "incident_id": str(source),
                "report_ids": [str(placed[2].report_id)],
                "expected_version": current + 1,
            },
        ),
        HTTPStatus.CONFLICT,
        "VERSION_CONFLICT",
    )
    assert body["details"] == [{"field": "expected_version", "message": f"current is {current}"}]


def test_split_all_is_400(client: TestClient, session: Session) -> None:
    placed = _three(session)
    source = placed[0].incident_id

    _error(
        client.post(
            SPLIT,
            json={
                "incident_id": str(source),
                "report_ids": [str(p.report_id) for p in placed],
                "expected_version": _version(session, source),
            },
        ),
        HTTPStatus.BAD_REQUEST,
        "SPLIT_WOULD_EMPTY_INCIDENT",
    )


def test_split_report_not_in_incident_is_400(client: TestClient, session: Session) -> None:
    placed = _three(session)
    source = placed[0].incident_id

    _error(
        client.post(
            SPLIT,
            json={
                "incident_id": str(source),
                "report_ids": [str(uuid.uuid4())],
                "expected_version": _version(session, source),
            },
        ),
        HTTPStatus.BAD_REQUEST,
        "REPORT_NOT_IN_INCIDENT",
    )


def test_split_unknown_incident_is_404(client: TestClient) -> None:
    _error(
        client.post(
            SPLIT,
            json={
                "incident_id": str(uuid.uuid4()),
                "report_ids": [str(uuid.uuid4())],
                "expected_version": 1,
            },
        ),
        HTTPStatus.NOT_FOUND,
        "INCIDENT_NOT_FOUND",
    )


def test_split_empty_report_ids_is_422(client: TestClient) -> None:
    _error(
        client.post(
            SPLIT,
            json={"incident_id": str(uuid.uuid4()), "report_ids": [], "expected_version": 1},
        ),
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "VALIDATION_ERROR",
    )


# POST /incident/undo-merge


def _join_event_id(session: Session, placed: Placed) -> uuid.UUID:
    found: uuid.UUID = session.scalars(
        select(IncidentEvent.id).where(
            IncidentEvent.kind == EventKind.MERGE.value,
            IncidentEvent.evidence["report_id"].astext == str(placed.report_id),
        )
    ).one()
    return found


def _undo(client: TestClient, incident_id: uuid.UUID, event_id: uuid.UUID, version: int) -> Any:
    return client.post(
        UNDO,
        json={
            "incident_id": str(incident_id),
            "event_id": str(event_id),
            "expected_version": version,
        },
    )


def test_undo_200(client: TestClient, session: Session) -> None:
    placed = _three(session)
    source = placed[0].incident_id

    response = _undo(client, source, _join_event_id(session, placed[2]), _version(session, source))

    assert response.status_code == HTTPStatus.OK, response.text
    body = response.json()
    assert body["report_ids_moved"] == [str(placed[2].report_id)]
    assert body["report_ids_skipped"] == []
    assert body["target"]["restored"] is False
    assert body["target"]["version"] == 1
    assert body["source"]["report_count"] == 2


def test_undo_twice_is_409(client: TestClient, session: Session) -> None:
    placed = _three(session)
    source = placed[0].incident_id
    event_id = _join_event_id(session, placed[2])
    assert _undo(client, source, event_id, _version(session, source)).status_code == 200

    _error(
        _undo(client, source, event_id, _version(session, source)),
        HTTPStatus.CONFLICT,
        "ALREADY_UNDONE",
    )


def test_undo_nothing_left_is_409(client: TestClient, session: Session) -> None:
    placed = _three(session)
    source = placed[0].incident_id
    event_id = _join_event_id(session, placed[2])
    split = client.post(
        SPLIT,
        json={
            "incident_id": str(source),
            "report_ids": [str(placed[2].report_id)],
            "expected_version": _version(session, source),
        },
    )
    assert split.status_code == HTTPStatus.OK

    _error(
        _undo(client, source, event_id, _version(session, source)),
        HTTPStatus.CONFLICT,
        "NOTHING_TO_UNDO",
    )


def test_undo_a_create_event_is_400(client: TestClient, session: Session) -> None:
    placed = _three(session)
    source = placed[0].incident_id
    create_id = session.scalars(
        select(IncidentEvent.id).where(
            IncidentEvent.incident_id == source, IncidentEvent.kind == EventKind.CREATE.value
        )
    ).one()

    _error(
        _undo(client, source, create_id, _version(session, source)),
        HTTPStatus.BAD_REQUEST,
        "EVENT_NOT_UNDOABLE",
    )


def test_undo_unknown_event_is_404(client: TestClient, session: Session) -> None:
    placed = _three(session)
    source = placed[0].incident_id

    _error(
        _undo(client, source, uuid.uuid4(), _version(session, source)),
        HTTPStatus.NOT_FOUND,
        "EVENT_NOT_FOUND",
    )


def test_undo_missing_event_id_is_422(client: TestClient) -> None:
    _error(
        client.post(UNDO, json={"incident_id": str(uuid.uuid4()), "expected_version": 1}),
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "VALIDATION_ERROR",
    )


# POST /incident/close and /incident/reopen


def test_close_then_reopen_200(client: TestClient, session: Session) -> None:
    incident = seed_incident(session)
    session.commit()

    closed = client.post(
        CLOSE,
        json={
            "incident_id": str(incident.id),
            "expected_version": 1,
            "reason": "resolved",
            "note": " Crew cleared it ",
        },
    )
    assert closed.status_code == HTTPStatus.OK, closed.text
    assert closed.json() == {
        "id": str(incident.id),
        "status": "closed",
        "closed_reason": "resolved",
        "version": 2,
    }

    reopened = client.post(REOPEN, json={"incident_id": str(incident.id), "expected_version": 2})
    assert reopened.status_code == HTTPStatus.OK, reopened.text
    assert reopened.json() == {
        "id": str(incident.id),
        "status": "open",
        "closed_reason": None,
        "version": 3,
    }
    notes = session.scalars(
        select(IncidentEvent.evidence).where(IncidentEvent.kind == EventKind.STATUS_CHANGE.value)
    ).all()
    assert {n["note"] for n in notes} == {"Crew cleared it", None}
    assert {n["actor_name"] for n in notes} == {"Sam"}


def test_close_closed_is_409(client: TestClient, session: Session) -> None:
    incident = seed_incident(session, status=IncidentStatus.CLOSED)
    session.commit()

    _error(
        client.post(
            CLOSE,
            json={"incident_id": str(incident.id), "expected_version": 1, "reason": "invalid"},
        ),
        HTTPStatus.CONFLICT,
        "INVALID_STATUS_TRANSITION",
    )


def test_reopen_stale_is_409(client: TestClient, session: Session) -> None:
    incident = seed_incident(session, status=IncidentStatus.CLOSED)
    session.commit()

    _error(
        client.post(REOPEN, json={"incident_id": str(incident.id), "expected_version": 9}),
        HTTPStatus.CONFLICT,
        "VERSION_CONFLICT",
    )


@pytest.mark.parametrize("path", [CLOSE, REOPEN])
def test_close_or_reopen_unknown_is_404(client: TestClient, path: str) -> None:
    body: dict[str, Any] = {"incident_id": str(uuid.uuid4()), "expected_version": 1}
    if path == CLOSE:
        body["reason"] = "resolved"

    _error(client.post(path, json=body), HTTPStatus.NOT_FOUND, "INCIDENT_NOT_FOUND")


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (CLOSE, {"expected_version": 1, "reason": "bored"}),
        (CLOSE, {"expected_version": 1, "reason": "resolved", "note": "x" * 501}),
        (CLOSE, {"expected_version": 1, "reason": "resolved", "actor_name": "Mallory"}),
        (REOPEN, {"expected_version": 0}),
    ],
    ids=["bad_reason", "long_note", "actor_name", "version_zero"],
)
def test_close_or_reopen_invalid_is_422(
    client: TestClient, path: str, body: dict[str, Any]
) -> None:
    _error(
        client.post(path, json={"incident_id": str(uuid.uuid4()), **body}),
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "VALIDATION_ERROR",
    )
