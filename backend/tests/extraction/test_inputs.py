import uuid
from pathlib import Path

import pytest

from app.domain.extraction_records import StoredReport
from app.extraction.inputs import NullTranscriptReader, PhotoUnreadable, ReportInputLoader
from tests.extraction.fakes import MemoryMediaStore

PHOTOS = Path(__file__).resolve().parent.parent / "fixtures" / "photos"


def _stored(*, text: str | None = "Tree down", photo_key: str | None = None) -> StoredReport:
    return StoredReport(
        report_id=uuid.uuid4(),
        text=text,
        photo_key=photo_key,
        audio_key=None,
        content_hash="h",
        deleted=False,
    )


def _loader(store: MemoryMediaStore) -> ReportInputLoader:
    return ReportInputLoader(store, NullTranscriptReader())


def test_good_photo_loads_with_its_mime_type() -> None:
    data = (PHOTOS / "tiny.jpg").read_bytes()
    store = MemoryMediaStore({"reports/a/photo.jpg": data})
    report = _stored(photo_key="reports/a/photo.jpg")

    loaded = _loader(store).load(report)

    assert loaded.report_id == report.report_id
    assert loaded.photo == data
    assert loaded.photo_mime_type == "image/jpeg"
    assert loaded.text == "Tree down"


def test_corrupt_photo_raises_unreadable() -> None:
    store = MemoryMediaStore({"k.jpg": (PHOTOS / "corrupt.jpg").read_bytes()})

    with pytest.raises(PhotoUnreadable, match=r"k\.jpg"):
        _loader(store).load(_stored(photo_key="k.jpg"))


def test_truncated_photo_raises_unreadable() -> None:
    store = MemoryMediaStore({"k.jpg": (PHOTOS / "tiny.jpg").read_bytes()[:300]})

    with pytest.raises(PhotoUnreadable):
        _loader(store).load(_stored(photo_key="k.jpg"))


def test_missing_media_raises_unreadable() -> None:
    with pytest.raises(PhotoUnreadable, match="not found"):
        _loader(MemoryMediaStore()).load(_stored(photo_key="reports/gone/photo.jpg"))


def test_any_read_error_raises_unreadable() -> None:
    class BrokenStore(MemoryMediaStore):
        def get(self, key: str) -> bytes:
            raise OSError("volume not mounted")

    with pytest.raises(PhotoUnreadable, match="volume not mounted"):
        _loader(BrokenStore()).load(_stored(photo_key="k.jpg"))


def test_text_only_skips_media() -> None:
    store = MemoryMediaStore()

    loaded = _loader(store).load(_stored(photo_key=None))

    assert loaded.photo is None
    assert loaded.photo_mime_type is None
    assert store.gets == []


def test_transcript_is_none_until_feature_12() -> None:
    loaded = _loader(MemoryMediaStore()).load(_stored())

    assert loaded.transcript is None
