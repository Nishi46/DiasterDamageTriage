"""Photo preparation (Feature 9 task 8). Images are generated in tmp_path, never committed."""

import io
from pathlib import Path

import pytest
from PIL import Image

from app.evals.dataset import MAX_PHOTO_BYTES, MAX_PHOTO_SIDE_PX
from app.evals.photos import PhotoConflictError, prepare
from tests.images import encode, heic, jpeg, make_exif


def _open(path: Path) -> Image.Image:
    return Image.open(io.BytesIO(path.read_bytes()))


def _noisy(width: int, height: int) -> Image.Image:
    return Image.merge("RGB", [Image.effect_noise((width, height), 90) for _ in range(3)])


@pytest.fixture
def originals(tmp_path: Path) -> Path:
    path = tmp_path / "originals"
    path.mkdir()
    return path


def test_gps_exif_is_stripped(originals: Path, tmp_path: Path) -> None:
    (originals / "oak.jpg").write_bytes(
        jpeg(exif=make_exif(lat=37.6624, lon=-121.8747, orientation=1))
    )
    dest = tmp_path / "photos"

    result = prepare(originals, dest)

    assert result.written == ["oak.jpg"]
    image = _open(dest / "oak.jpg")
    assert dict(image.getexif()) == {}
    assert "exif" not in image.info and "icc_profile" not in image.info


def test_orientation_is_applied_before_stripping(originals: Path, tmp_path: Path) -> None:
    # Orientation 6: the stored pixels are landscape, the photo is portrait.
    (originals / "pole.jpg").write_bytes(jpeg(64, 48, exif=make_exif(orientation=6)))

    prepare(originals, tmp_path / "photos")

    assert _open(tmp_path / "photos" / "pole.jpg").size == (48, 64)


def test_a_large_input_comes_out_at_1280_on_the_long_side(originals: Path, tmp_path: Path) -> None:
    (originals / "big.jpg").write_bytes(encode(Image.new("RGB", (4000, 3000), "gray"), "JPEG"))

    prepare(originals, tmp_path / "photos")

    image = _open(tmp_path / "photos" / "big.jpg")
    assert image.size == (MAX_PHOTO_SIDE_PX, 960)
    assert image.format == "JPEG"


def test_a_noisy_large_input_ends_within_the_size_limit(originals: Path, tmp_path: Path) -> None:
    (originals / "noise.png").write_bytes(encode(_noisy(3000, 2250), "PNG"))

    prepare(originals, tmp_path / "photos")

    assert (tmp_path / "photos" / "noise.jpg").stat().st_size <= MAX_PHOTO_BYTES


def test_heic_input_works_and_names_are_slugified(originals: Path, tmp_path: Path) -> None:
    (originals / "IMG_0042.HEIC").write_bytes(heic())

    result = prepare(originals, tmp_path / "photos")

    assert result.written == ["img-0042.jpg"]
    assert _open(tmp_path / "photos" / "img-0042.jpg").format == "JPEG"


def test_re_preparing_the_same_input_is_byte_identical(originals: Path, tmp_path: Path) -> None:
    (originals / "oak.jpg").write_bytes(jpeg(200, 150, exif=make_exif(lat=37.66, lon=-121.87)))
    dest = tmp_path / "photos"
    prepare(originals, dest)
    first = (dest / "oak.jpg").read_bytes()

    again = prepare(originals, dest)
    prepare(originals, tmp_path / "elsewhere")

    assert again.written == [] and again.unchanged == ["oak.jpg"]
    assert (dest / "oak.jpg").read_bytes() == first
    assert (tmp_path / "elsewhere" / "oak.jpg").read_bytes() == first


def test_changed_bytes_are_refused_without_force(originals: Path, tmp_path: Path) -> None:
    dest = tmp_path / "photos"
    (originals / "oak.jpg").write_bytes(jpeg(color="red"))
    (originals / "elm.jpg").write_bytes(jpeg(color="green"))
    prepare(originals, dest)
    before = (dest / "oak.jpg").read_bytes()
    (originals / "oak.jpg").write_bytes(jpeg(color="blue"))
    (originals / "ash.jpg").write_bytes(jpeg(color="white"))

    with pytest.raises(PhotoConflictError, match=r"oak\.jpg"):
        prepare(originals, dest)
    # Nothing is written when any file conflicts, not even the new one.
    assert (dest / "oak.jpg").read_bytes() == before
    assert not (dest / "ash.jpg").exists()

    forced = prepare(originals, dest, force=True)
    assert forced.written == ["ash.jpg", "oak.jpg"]
    assert (dest / "oak.jpg").read_bytes() != before


def test_two_originals_with_one_prepared_name_are_refused(originals: Path, tmp_path: Path) -> None:
    (originals / "Oak 1.jpg").write_bytes(jpeg())
    (originals / "oak-1.png").write_bytes(encode(Image.new("RGB", (8, 8)), "PNG"))

    with pytest.raises(PhotoConflictError, match=r"oak-1\.jpg"):
        prepare(originals, tmp_path / "photos")


def test_other_files_are_skipped_and_listed(originals: Path, tmp_path: Path) -> None:
    (originals / "oak.jpg").write_bytes(jpeg())
    (originals / "notes.txt").write_text("hi")
    (originals / ".DS_Store").write_bytes(b"\0")

    result = prepare(originals, tmp_path / "photos")

    assert result.skipped == ["notes.txt"]
    assert sorted(p.name for p in (tmp_path / "photos").iterdir()) == ["oak.jpg"]


def test_a_missing_originals_folder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        prepare(tmp_path / "nope", tmp_path / "photos")
