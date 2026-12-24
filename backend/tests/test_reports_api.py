import io
import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_intake_manager, get_rate_limiter
from app.config import Settings, get_settings
from app.db.session import get_session, get_session_factory
from app.main import create_app
from app.models.queue_jobs import QueueJob
from app.models.reports import Report
from app.rate_limit import RateLimiter
from tests import images

REPORTS_PATH = "/api/v1/reports"
ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")


@pytest.fixture
def media_dir(tmp_path: Path) -> Path:
    return tmp_path / "media"


@pytest.fixture
def limiter() -> RateLimiter:
    return RateLimiter({"intake": 10})


SIMULATOR_TOKEN = "sim-token-for-the-api-tests-0123456789"


@pytest.fixture
def app(session_factory: sessionmaker[Session], media_dir: Path, limiter: RateLimiter) -> FastAPI:
    return build_app(session_factory, media_dir, limiter)


def build_app(
    session_factory: sessionmaker[Session],
    media_dir: Path,
    limiter: RateLimiter,
    *,
    simulator_token: str | None = None,
) -> FastAPI:
    settings = Settings(
        _env_file=None,
        media_local_dir=media_dir,
        intake_passcode=None,
        simulator_token=simulator_token,
    )
    app = create_app(settings)

    def override_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def fields(**overrides: Any) -> dict[str, str]:
    data: dict[str, Any] = {
        "client_submission_id": str(uuid.uuid4()),
        "text": "Large oak down across Main St",
        "latitude": "37.6624",
        "longitude": "-121.8747",
        "accuracy_m": "12",
        "location_source": "gps",
        "submitted_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }
    data.update(overrides)
    return {k: str(v) for k, v in data.items() if v is not None}


def photo_file(data: bytes, name: str = "photo.jpg") -> dict[str, tuple[str, bytes, str]]:
    return {"photo": (name, data, "image/jpeg")}


def count(session: Session, model: type[Report] | type[QueueJob]) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_happy_path_end_to_end(client: TestClient, session: Session, media_dir: Path) -> None:
    data = fields()
    rotated = images.jpeg(400, 200, exif=images.make_exif(orientation=6))

    response = client.post(REPORTS_PATH, data=data, files=photo_file(rotated))

    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {
        "report_id",
        "client_submission_id",
        "status",
        "location_source",
        "created_at",
    }
    assert body["client_submission_id"] == data["client_submission_id"]
    assert body["status"] == "received"
    assert body["location_source"] == "gps"
    assert ISO_Z.match(body["created_at"])

    report = session.scalars(select(Report)).one()
    assert str(report.id) == body["report_id"]
    job = session.scalars(select(QueueJob)).one()
    assert job.payload == {"report_id": body["report_id"]}
    assert job.dedupe_key == body["report_id"]

    stored = Image.open(io.BytesIO((media_dir / str(report.photo_key)).read_bytes()))
    assert stored.format == "JPEG"
    assert len(stored.getexif()) == 0
    assert stored.size == (200, 400)  # upright portrait


def test_text_only_report(client: TestClient, session: Session) -> None:
    response = client.post(REPORTS_PATH, data=fields(), files={})
    assert response.status_code == 201
    assert session.scalars(select(Report)).one().photo_key is None


def test_repeat_id_returns_200_with_the_same_body(client: TestClient, session: Session) -> None:
    data = fields()
    first = client.post(REPORTS_PATH, data=data, files=photo_file(images.jpeg()))
    second = client.post(REPORTS_PATH, data=data, files=photo_file(images.jpeg()))

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json() == first.json()
    assert count(session, Report) == 1
    assert count(session, QueueJob) == 1


def test_content_length_over_the_limit_is_413_before_parsing(client: TestClient) -> None:
    # The body is one byte of junk: a 413 (not a parse error) proves the header was checked first.
    response = client.post(
        REPORTS_PATH,
        content=b"x",
        headers={"content-type": "multipart/form-data; boundary=x", "content-length": "99999999"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_a_renamed_text_file_is_415(client: TestClient, session: Session) -> None:
    response = client.post(
        REPORTS_PATH, data=fields(), files=photo_file(b"just some text\n" * 50, "notes.jpg")
    )
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"
    assert count(session, Report) == 0


def test_outside_service_area_is_422(client: TestClient) -> None:
    response = client.post(REPORTS_PATH, data=fields(latitude="37.7749", longitude="-122.4194"))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "OUTSIDE_SERVICE_AREA"


def test_exif_outside_town_is_accepted(client: TestClient) -> None:
    # Edge case 5: 201, not 422.
    response = client.post(
        REPORTS_PATH,
        data=fields(
            location_source="none",
            latitude=None,
            longitude=None,
            accuracy_m=None,
            exif_latitude="37.7749",
            exif_longitude="-122.4194",
            exif_taken_at=datetime.now(UTC).isoformat(),
        ),
    )
    assert response.status_code == 201
    assert response.json()["location_source"] == "none"


def test_validation_errors_name_their_fields(client: TestClient) -> None:
    response = client.post(REPORTS_PATH, data=fields(text="   ", accuracy_m=None))
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert {d["field"] for d in error["details"]} == {"text", "accuracy_m"}


def test_a_non_uuid_submission_id_is_rejected_for_residents(client: TestClient) -> None:
    response = client.post(REPORTS_PATH, data=fields(client_submission_id="sim:1:2"))
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "client_submission_id"


def test_source_is_not_allowed_without_the_simulator_token(client: TestClient) -> None:
    response = client.post(REPORTS_PATH, data=fields(source="simulator"))
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "source"


def test_photo_as_a_plain_field_is_rejected(client: TestClient) -> None:
    response = client.post(REPORTS_PATH, data=fields(photo="not-a-file"))
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "photo"


def test_rate_limit_is_429_with_retry_after(client: TestClient) -> None:
    for _ in range(10):
        assert client.post(REPORTS_PATH, data=fields()).status_code == 201

    response = client.post(REPORTS_PATH, data=fields())

    assert response.status_code == 429
    assert response.json()["error"]["code"] == "RATE_LIMITED"
    assert 1 <= int(response.headers["retry-after"]) <= 60


def test_a_repeat_is_not_rate_limited(client: TestClient) -> None:
    first = fields()
    client.post(REPORTS_PATH, data=first)
    for _ in range(9):
        client.post(REPORTS_PATH, data=fields())
    assert client.post(REPORTS_PATH, data=fields()).status_code == 429
    assert client.post(REPORTS_PATH, data=first).status_code == 200


def test_unexpected_failure_is_500_with_the_error_shape(app: FastAPI) -> None:
    class Broken:
        def submit(self, command: object) -> None:
            raise RuntimeError("boom")

    app.dependency_overrides[get_intake_manager] = lambda: Broken()
    response = TestClient(app, raise_server_exceptions=False).post(REPORTS_PATH, data=fields())
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"


def test_a_chunked_body_over_the_limit_is_413(
    session_factory: sessionmaker[Session], media_dir: Path, limiter: RateLimiter
) -> None:
    # No Content-Length, and the bytes are in a text field rather than the photo, so neither the
    # header check nor the photo's size check can catch it: only the streamed byte count can.
    # Without that count this reaches form validation and gets a 422.
    settings = Settings(
        _env_file=None, media_local_dir=media_dir, intake_passcode=None, max_photo_bytes=2_000
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    boundary = "streamtest"

    def body() -> Iterator[bytes]:
        yield f'--{boundary}\r\nContent-Disposition: form-data; name="text"\r\n\r\n'.encode()
        for _ in range(100):  # 100 KB, past 2 KB plus the 64 KiB form overhead
            yield b"x" * 1_024
        yield f"\r\n--{boundary}--\r\n".encode()

    response = TestClient(app).post(
        REPORTS_PATH,
        content=body(),
        headers={"content-type": f"multipart/form-data; boundary={boundary}"},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_repeat_from_another_ip_returns_200_same_body(app: FastAPI, session: Session) -> None:
    data = fields()
    first = TestClient(app, client=("203.0.113.10", 5000)).post(
        REPORTS_PATH, data=data, files=photo_file(images.jpeg())
    )
    second = TestClient(app, client=("198.51.100.20", 5000)).post(
        REPORTS_PATH, data=data, files=photo_file(images.jpeg())
    )

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json() == first.json()
    assert count(session, Report) == 1


@pytest.fixture
def simulator_app(
    session_factory: sessionmaker[Session], media_dir: Path, limiter: RateLimiter
) -> FastAPI:
    return build_app(session_factory, media_dir, limiter, simulator_token=SIMULATOR_TOKEN)


def test_the_simulator_token_skips_the_rate_limit(simulator_app: FastAPI) -> None:
    client = TestClient(simulator_app, headers={"X-Simulator-Token": SIMULATOR_TOKEN})

    statuses = [client.post(REPORTS_PATH, data=fields()).status_code for _ in range(15)]

    assert statuses == [201] * 15


def test_the_simulator_token_allows_source_received_time_and_sim_ids(
    simulator_app: FastAPI, session: Session
) -> None:
    client = TestClient(simulator_app, headers={"X-Simulator-Token": SIMULATOR_TOKEN})
    received_at = datetime(2026, 1, 15, 8, 0, 0, 1000, tzinfo=UTC)

    response = client.post(
        REPORTS_PATH,
        data=fields(
            client_submission_id="sim:x:1",
            source="eval",
            simulated_received_at=received_at.isoformat().replace("+00:00", "Z"),
        ),
    )

    assert response.status_code == 201
    report = session.scalars(select(Report)).one()
    assert report.client_submission_id == "sim:x:1"
    assert report.source == "eval"
    assert report.received_at == received_at


def test_a_wrong_simulator_token_is_treated_as_a_resident(simulator_app: FastAPI) -> None:
    client = TestClient(simulator_app, headers={"X-Simulator-Token": "not-the-token"})

    assert client.post(REPORTS_PATH, data=fields(source="eval")).status_code == 422
    for _ in range(10):
        assert client.post(REPORTS_PATH, data=fields()).status_code == 201
    assert client.post(REPORTS_PATH, data=fields()).status_code == 429


def test_a_token_header_is_ignored_when_no_token_is_configured(client: TestClient) -> None:
    response = client.post(
        REPORTS_PATH,
        data=fields(source="eval"),
        headers={"X-Simulator-Token": SIMULATOR_TOKEN},
    )
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "source"
