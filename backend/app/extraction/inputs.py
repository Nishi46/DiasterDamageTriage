"""What the model sees for one report: its text, transcript and photo bytes."""

import io
import uuid
import warnings
from dataclasses import dataclass
from typing import Protocol

from PIL import Image

from app.domain.extraction_records import StoredReport
from app.media.store import MediaNotFound, MediaStore


@dataclass(frozen=True, slots=True)
class ReportInput:
    report_id: uuid.UUID
    text: str | None
    transcript: str | None
    photo: bytes | None
    photo_mime_type: str | None


class PhotoUnreadable(Exception):
    """The photo is missing or isn't an image we can decode (PHOTO_UNREADABLE)."""


class TranscriptReader(Protocol):
    def transcript_for(self, report_id: uuid.UUID) -> str | None: ...


class NullTranscriptReader:
    """No transcripts until Feature 12 adds voice notes."""

    def transcript_for(self, report_id: uuid.UUID) -> str | None:
        return None


def _mime_type(data: bytes) -> str:
    # verify() checks structure cheaply but can't be followed by load(), and doesn't catch
    # every truncation, so the image is opened twice: once to verify, once to decode fully.
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
            image_format = image.format
        with Image.open(io.BytesIO(data)) as image:
            image.load()
    mime = Image.MIME.get(image_format or "")
    if mime is None:
        raise ValueError(f"unsupported image format {image_format!r}")
    return mime


class ReportInputLoader:
    def __init__(self, media: MediaStore, transcripts: TranscriptReader) -> None:
        self._media = media
        self._transcripts = transcripts

    def load(self, report: StoredReport) -> ReportInput:
        photo: bytes | None = None
        mime: str | None = None
        if report.photo_key is not None:
            photo, mime = self._photo(report.photo_key)
        return ReportInput(
            report_id=report.report_id,
            text=report.text,
            transcript=self._transcripts.transcript_for(report.report_id),
            photo=photo,
            photo_mime_type=mime,
        )

    def _photo(self, key: str) -> tuple[bytes, str]:
        try:
            data = self._media.get(key)
        except MediaNotFound as err:
            raise PhotoUnreadable(f"photo {key} not found in the media store") from err
        except Exception as err:
            raise PhotoUnreadable(f"photo {key} could not be read: {err}") from err
        try:
            return data, _mime_type(data)
        except Exception as err:
            # Pillow raises many types (UnidentifiedImageError, OSError, SyntaxError...).
            raise PhotoUnreadable(f"photo {key} is not a readable image: {err}") from err
