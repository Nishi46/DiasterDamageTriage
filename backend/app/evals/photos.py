"""Prepare the dataset's photos: the only copies that are ever committed.

Each original is turned upright (EXIF orientation), stripped of every metadata block (GPS
included: many are the user's own photos from around their town), shrunk to
`MAX_PHOTO_SIDE_PX` on the long side and saved as a JPEG of at most `MAX_PHOTO_BYTES`.

The content hash is taken over these bytes, so a prepared photo is never silently replaced:
`prepare` refuses when an existing copy's bytes would change, unless `force=True`.
"""

import io
from dataclasses import dataclass, field
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

from app.evals.dataset import MAX_PHOTO_BYTES, MAX_PHOTO_SIDE_PX, photo_file_name

pillow_heif.register_heif_opener()

PHOTO_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"})
START_QUALITY = 80
QUALITY_STEP = 5
MIN_QUALITY = 40
# Past MIN_QUALITY, shrink the image by this factor and start again from START_QUALITY.
SHRINK_FACTOR = 0.85


class PhotoConflictError(Exception):
    """Preparing would replace a committed photo's bytes, or two originals share one name."""


@dataclass
class PrepareResult:
    written: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _flatten(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return image.convert("RGB")


def _encode(image: Image.Image, quality: int) -> bytes:
    out = io.BytesIO()
    # exif=b"" and no icc_profile: the file carries pixels only.
    image.save(out, format="JPEG", quality=quality, exif=b"")
    return out.getvalue()


def prepare_bytes(data: bytes) -> bytes:
    """One original's bytes in, the committed JPEG's bytes out. Deterministic."""
    with Image.open(io.BytesIO(data)) as original:
        upright = ImageOps.exif_transpose(original)
        image = _flatten(upright)
    image.info = {}
    side = MAX_PHOTO_SIDE_PX
    while True:
        sized = image.copy()
        sized.thumbnail((side, side), Image.Resampling.LANCZOS)
        for quality in range(START_QUALITY, MIN_QUALITY - 1, -QUALITY_STEP):
            encoded = _encode(sized, quality)
            if len(encoded) <= MAX_PHOTO_BYTES:
                return encoded
        side = int(max(sized.size) * SHRINK_FACTOR)


def prepare(src_dir: Path, dest_dir: Path, *, force: bool = False) -> PrepareResult:
    """Prepare every photo in `src_dir` into `dest_dir`. Writes nothing if any file conflicts."""
    if not src_dir.is_dir():
        raise FileNotFoundError(f"No originals folder at {src_dir}")
    result = PrepareResult()
    prepared: dict[str, tuple[Path, bytes]] = {}
    conflicts: list[str] = []
    for source in sorted(src_dir.iterdir()):
        if source.name.startswith(".") or not source.is_file():
            continue
        if source.suffix.lower() not in PHOTO_SUFFIXES:
            result.skipped.append(source.name)
            continue
        name = photo_file_name(source.name)
        if name in prepared:
            other = prepared[name][0].name
            conflicts.append(f"{source.name} and {other} would both become {name}; rename one")
            continue
        prepared[name] = (source, prepare_bytes(source.read_bytes()))

    to_write: list[tuple[str, bytes]] = []
    for name, (source, data) in sorted(prepared.items()):
        target = dest_dir / name
        if target.is_file() and target.read_bytes() == data:
            result.unchanged.append(name)
            continue
        if target.is_file() and not force:
            conflicts.append(
                f"{name} (from {source.name}) would change; its content hash and recorded "
                "extraction would no longer match. Pass force=True (--force) to replace it"
            )
            continue
        to_write.append((name, data))
    if conflicts:
        raise PhotoConflictError("\n".join(conflicts))

    dest_dir.mkdir(parents=True, exist_ok=True)
    for name, data in to_write:
        (dest_dir / name).write_bytes(data)
        result.written.append(name)
    return result
