"""Is this upload a safe photo? Bytes in; a metadata-free, upright JPEG plus EXIF facts out.

Order matters: size, then the header (type and pixel count) before any full decode, so a
pixel bomb never reaches `load()`. EXIF is read from the original, before it is stripped.
"""

import io
import threading
import warnings
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any
from zoneinfo import ZoneInfo

import pillow_heif
from PIL import ExifTags, Image, ImageOps, UnidentifiedImageError

from app.domain.geo import LonLat
from app.domain.location import ExifFacts

pillow_heif.register_heif_opener()

ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP", "HEIF")
_EXIF_DATETIME_FORMAT = "%Y:%m:%d %H:%M:%S"
_DATETIME_ORIGINAL = 36867
_OFFSET_TIME_ORIGINAL = 36881


class PhotoTooLarge(Exception):
    """Over the byte limit (HTTP 413)."""


class UnsupportedPhoto(Exception):
    """Not an allowed type, too many pixels, or it doesn't decode (HTTP 415)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class PhotoLimits:
    max_bytes: int
    max_pixels: int
    max_side_px: int
    jpeg_quality: int
    tz: ZoneInfo
    # Each decode can hold a few hundred MB at the pixel cap, so bound how many run at once.
    max_concurrent_decodes: int = 2


@dataclass(frozen=True, slots=True)
class ProcessedPhoto:
    jpeg: bytes
    width: int
    height: int
    exif: ExifFacts


def _to_float(value: Any) -> float:
    return float(value)


def _gps_coordinate(dms: Any, ref: Any, negative_ref: str) -> float:
    degrees, minutes, seconds = (_to_float(part) for part in dms)
    value = degrees + minutes / 60 + seconds / 3600
    return -value if str(ref).strip().upper() == negative_ref else value


def _read_gps(exif: Image.Exif) -> LonLat | None:
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    try:
        lat = _gps_coordinate(gps[ExifTags.GPS.GPSLatitude], gps[ExifTags.GPS.GPSLatitudeRef], "S")
        lon = _gps_coordinate(
            gps[ExifTags.GPS.GPSLongitude], gps[ExifTags.GPS.GPSLongitudeRef], "W"
        )
        return LonLat(lon=lon, lat=lat)
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None


def _parse_offset(raw: Any) -> timezone | None:
    text = str(raw).strip()
    if len(text) != 6 or text[0] not in "+-" or text[3] != ":":
        return None
    try:
        hours, minutes = int(text[1:3]), int(text[4:6])
    except ValueError:
        return None
    sign = -1 if text[0] == "-" else 1
    return timezone(sign * timedelta(hours=hours, minutes=minutes))


def _read_taken_at(exif: Image.Exif, tz: ZoneInfo) -> datetime | None:
    ifd = exif.get_ifd(ExifTags.IFD.Exif)
    raw = ifd.get(_DATETIME_ORIGINAL)
    if raw is None:
        return None
    try:
        naive = datetime.strptime(str(raw).strip().rstrip("\x00"), _EXIF_DATETIME_FORMAT)
    except ValueError:
        return None
    offset = _parse_offset(ifd.get(_OFFSET_TIME_ORIGINAL, ""))
    # No offset recorded: assume the photo was taken in the town's time zone.
    return naive.replace(tzinfo=offset or tz).astimezone(UTC)


def _read_exif(image: Image.Image, tz: ZoneInfo) -> ExifFacts:
    try:
        exif = image.getexif()
    except Exception:
        # Malformed EXIF only costs us the location hint; the photo itself may be fine.
        return ExifFacts()
    return ExifFacts(point=_read_gps(exif), taken_at=_read_taken_at(exif, tz))


def _flatten(image: Image.Image) -> Image.Image:
    has_alpha = image.mode in ("RGBA", "LA", "PA") or (
        image.mode == "P" and "transparency" in image.info
    )
    if not has_alpha:
        return image.convert("RGB")
    rgba = image.convert("RGBA")
    background = Image.new("RGB", rgba.size, (255, 255, 255))
    background.paste(rgba, mask=rgba.getchannel("A"))
    return background


@lru_cache
def _decode_slots(size: int) -> threading.BoundedSemaphore:
    # One semaphore per process for a given size: every request's processor shares it.
    return threading.BoundedSemaphore(size)


class PhotoProcessor:
    def __init__(self, limits: PhotoLimits) -> None:
        self._limits = limits

    @property
    def max_bytes(self) -> int:
        return self._limits.max_bytes

    def process(self, data: bytes) -> ProcessedPhoto:
        if len(data) > self._limits.max_bytes:
            raise PhotoTooLarge
        with _decode_slots(self._limits.max_concurrent_decodes), warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            try:
                return self._process(data)
            except (Image.DecompressionBombError, Image.DecompressionBombWarning) as err:
                raise UnsupportedPhoto("too_many_pixels") from err

    def _process(self, data: bytes) -> ProcessedPhoto:
        try:
            image = Image.open(io.BytesIO(data), formats=ALLOWED_FORMATS)
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as err:
            raise UnsupportedPhoto("unsupported_type") from err
        with image:
            width, height = image.size
            if width * height > self._limits.max_pixels:
                raise UnsupportedPhoto("too_many_pixels")
            exif = _read_exif(image, self._limits.tz)
            side = self._limits.max_side_px
            try:
                if image.format == "JPEG":
                    # Decode at a reduced scale: never hold the full-size bitmap in memory.
                    # draft() needs the target's real shape, or it keeps full scale.
                    ratio = side / max(width, height)
                    if ratio < 1:
                        image.draft("RGB", (round(width * ratio), round(height * ratio)))
                image.load()
                if max(image.size) > side:
                    # Shrink before the transpose and flatten copies, not after.
                    image.thumbnail((side, side), Image.Resampling.LANCZOS)
                upright = ImageOps.exif_transpose(image)
                rgb = _flatten(upright)
            except (OSError, ValueError, SyntaxError, EOFError) as err:
                raise UnsupportedPhoto("decode_failed") from err
        rgb.thumbnail((side, side), Image.Resampling.LANCZOS)
        rgb.info = {}
        out = io.BytesIO()
        rgb.save(out, format="JPEG", quality=self._limits.jpeg_quality, exif=b"")
        return ProcessedPhoto(jpeg=out.getvalue(), width=rgb.width, height=rgb.height, exif=exif)
