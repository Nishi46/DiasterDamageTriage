from pathlib import Path

import pytest

from app.media.local import LocalMediaStore
from app.media.store import InvalidMediaKey, MediaNotFound, MediaStore


@pytest.fixture
def store(tmp_path: Path) -> LocalMediaStore:
    return LocalMediaStore(root=tmp_path, public_base_url="/media")


def test_it_satisfies_the_protocol(store: LocalMediaStore) -> None:
    media: MediaStore = store
    assert media is store


def test_round_trip(store: LocalMediaStore, tmp_path: Path) -> None:
    store.put("reports/abc/photo.jpg", b"jpeg-bytes", "image/jpeg")
    assert store.get("reports/abc/photo.jpg") == b"jpeg-bytes"
    assert (tmp_path / "reports" / "abc" / "photo.jpg").read_bytes() == b"jpeg-bytes"


def test_put_overwrites(store: LocalMediaStore) -> None:
    store.put("a/b.jpg", b"one", "image/jpeg")
    store.put("a/b.jpg", b"two", "image/jpeg")
    assert store.get("a/b.jpg") == b"two"


def test_put_leaves_no_temp_files(store: LocalMediaStore, tmp_path: Path) -> None:
    store.put("a/b.jpg", b"one", "image/jpeg")
    assert sorted(p.name for p in (tmp_path / "a").iterdir()) == ["b.jpg"]


def test_get_of_a_missing_key_raises(store: LocalMediaStore) -> None:
    with pytest.raises(MediaNotFound):
        store.get("reports/missing/photo.jpg")


@pytest.mark.parametrize(
    "key",
    [
        "../etc/passwd",
        "reports/../../etc/passwd",
        "/etc/passwd",
        "Reports/x.jpg",
        "",
        "reports//x.jpg",
        "reports/x.jpg/",
        "reports/./x.jpg",
        "reports/x .jpg",
    ],
)
def test_unsafe_keys_are_rejected(store: LocalMediaStore, key: str) -> None:
    with pytest.raises(InvalidMediaKey):
        store.put(key, b"x", "image/jpeg")
    with pytest.raises(InvalidMediaKey):
        store.get(key)
    with pytest.raises(InvalidMediaKey):
        store.delete(key)


def test_delete_twice_is_harmless(store: LocalMediaStore) -> None:
    store.put("a/b.jpg", b"one", "image/jpeg")
    store.delete("a/b.jpg")
    store.delete("a/b.jpg")
    with pytest.raises(MediaNotFound):
        store.get("a/b.jpg")


def test_get_url(store: LocalMediaStore) -> None:
    assert store.get_url("reports/abc/photo.jpg") == "/media/reports/abc/photo.jpg"


def test_get_url_strips_a_trailing_slash(tmp_path: Path) -> None:
    store = LocalMediaStore(root=tmp_path, public_base_url="/media/")
    assert store.get_url("a/b.jpg") == "/media/a/b.jpg"
