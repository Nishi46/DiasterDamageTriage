"""Images built with Pillow at test time, so no binary fixtures live in the repo."""

import io
from datetime import datetime

import pillow_heif
from PIL import ExifTags, Image

pillow_heif.register_heif_opener()

ORIENTATION_TAG = 0x0112
DATETIME_ORIGINAL_TAG = 36867
OFFSET_TIME_ORIGINAL_TAG = 36881


def _dms(value: float) -> tuple[float, float, float]:
    value = abs(value)
    degrees = int(value)
    minutes_float = (value - degrees) * 60
    minutes = int(minutes_float)
    seconds = round((minutes_float - minutes) * 60, 4)
    return (float(degrees), float(minutes), seconds)


def make_exif(
    *,
    orientation: int | None = None,
    lat: float | None = None,
    lon: float | None = None,
    taken_at: datetime | None = None,
    offset: str | None = None,
) -> Image.Exif:
    exif = Image.Exif()
    if orientation is not None:
        exif[ORIENTATION_TAG] = orientation
    if lat is not None and lon is not None:
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
        gps[ExifTags.GPS.GPSLatitudeRef] = "N" if lat >= 0 else "S"
        gps[ExifTags.GPS.GPSLatitude] = _dms(lat)
        gps[ExifTags.GPS.GPSLongitudeRef] = "E" if lon >= 0 else "W"
        gps[ExifTags.GPS.GPSLongitude] = _dms(lon)
    if taken_at is not None or offset is not None:
        ifd = exif.get_ifd(ExifTags.IFD.Exif)
        if taken_at is not None:
            ifd[DATETIME_ORIGINAL_TAG] = taken_at.strftime("%Y:%m:%d %H:%M:%S")
        if offset is not None:
            ifd[OFFSET_TIME_ORIGINAL_TAG] = offset
    return exif


def encode(image: Image.Image, fmt: str, exif: Image.Exif | None = None, **params: object) -> bytes:
    buffer = io.BytesIO()
    if exif is not None:
        params["exif"] = exif
    image.save(buffer, format=fmt, **params)
    return buffer.getvalue()


def jpeg(
    width: int = 64, height: int = 48, exif: Image.Exif | None = None, color: str = "red"
) -> bytes:
    return encode(Image.new("RGB", (width, height), color), "JPEG", exif)


def png_with_alpha(width: int = 32, height: int = 32) -> bytes:
    return encode(Image.new("RGBA", (width, height), (0, 0, 255, 0)), "PNG")


def webp(width: int = 32, height: int = 32) -> bytes:
    return encode(Image.new("RGB", (width, height), "green"), "WEBP")


def heic(width: int = 32, height: int = 32, exif: Image.Exif | None = None) -> bytes:
    return encode(Image.new("RGB", (width, height), "yellow"), "HEIF", exif)


def gif(width: int = 16, height: int = 16) -> bytes:
    return encode(Image.new("RGB", (width, height), "white"), "GIF")


def jpeg_with_icc(width: int = 32, height: int = 32) -> bytes:
    return encode(Image.new("RGB", (width, height), "red"), "JPEG", icc_profile=b"fake-icc" * 8)
