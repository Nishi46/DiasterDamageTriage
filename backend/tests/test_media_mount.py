"""Photos are private (Feature 7): there is no public `/media` mount, so a stored photo is
reachable only through `GET /api/v1/report/photo`, behind dispatcher login."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.api.schemas.incident_detail import REPORT_PHOTO_PATH
from app.config import Settings
from app.main import create_app
from app.media.local import LocalMediaStore

KEY = "reports/abc/photo.jpg"


def _stored(tmp_path: Path) -> Settings:
    settings = Settings(_env_file=None, media_local_dir=tmp_path)
    LocalMediaStore(root=tmp_path, public_base_url=settings.media_public_base_url).put(
        KEY, b"jpeg-bytes", "image/jpeg"
    )
    return settings


def test_a_stored_photo_has_no_public_url(tmp_path: Path) -> None:
    client = TestClient(create_app(_stored(tmp_path)))

    response = client.get(f"/media/{KEY}")

    assert response.status_code == 404
    assert b"jpeg-bytes" not in response.content


def test_the_photo_endpoint_needs_the_dispatcher_cookie(tmp_path: Path) -> None:
    client = TestClient(create_app(_stored(tmp_path)))

    response = client.get(
        REPORT_PHOTO_PATH, params={"report_id": "00000000-0000-0000-0000-000000000000"}
    )

    assert response.status_code == 401


def test_no_static_mount_is_registered(tmp_path: Path) -> None:
    app = create_app(_stored(tmp_path))

    assert not [route for route in app.routes if getattr(route, "name", None) == "media"]
