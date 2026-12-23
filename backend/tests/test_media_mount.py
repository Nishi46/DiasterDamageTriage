from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.media.local import LocalMediaStore


def test_a_stored_photo_is_served_at_its_url(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, media_local_dir=tmp_path)
    store = LocalMediaStore(root=tmp_path, public_base_url=settings.media_public_base_url)
    store.put("reports/abc/photo.jpg", b"jpeg-bytes", "image/jpeg")

    client = TestClient(create_app(settings))
    response = client.get(store.get_url("reports/abc/photo.jpg"))

    assert response.status_code == 200
    assert response.content == b"jpeg-bytes"


def test_the_mount_does_not_escape_its_directory(tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("nope")
    media = tmp_path / "media"
    media.mkdir()
    client = TestClient(create_app(Settings(_env_file=None, media_local_dir=media)))
    assert client.get("/media/../secret.txt").status_code == 404
    assert client.get("/media/%2e%2e/secret.txt").status_code == 404


def test_a_missing_media_directory_does_not_stop_the_app(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, media_local_dir=tmp_path / "not-yet")
    client = TestClient(create_app(settings))
    assert client.get("/media/reports/x/photo.jpg").status_code == 404


def test_no_mount_for_supabase(tmp_path: Path) -> None:
    (tmp_path / "a.jpg").write_bytes(b"x")
    settings = Settings(
        _env_file=None,
        media_local_dir=tmp_path,
        media_store="supabase",
        supabase_url="https://example.supabase.co",
        supabase_service_key="key",
        supabase_bucket="photos",
    )
    client = TestClient(create_app(settings))
    assert client.get("/media/a.jpg").status_code == 404
