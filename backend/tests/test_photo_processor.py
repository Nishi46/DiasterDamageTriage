import io
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

from app.media.photo import (
    PhotoLimits,
    PhotoProcessor,
    PhotoTooLarge,
    UnsupportedPhoto,
)
from tests import images

LIMITS = PhotoLimits(
    max_bytes=10 * 1024 * 1024,
    max_pixels=40_000_000,
    max_side_px=1600,
    jpeg_quality=85,
    tz=ZoneInfo("America/Los_Angeles"),
)


@pytest.fixture
def processor() -> PhotoProcessor:
    return PhotoProcessor(LIMITS)


def open_output(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    assert image.format == "JPEG"
    return image


def test_a_plain_jpeg_comes_out_as_a_jpeg(processor: PhotoProcessor) -> None:
    result = processor.process(images.jpeg(64, 48))
    out = open_output(result.jpeg)
    assert out.size == (64, 48)
    assert (result.width, result.height) == (64, 48)


def test_output_has_no_metadata(processor: PhotoProcessor) -> None:
    exif = images.make_exif(
        orientation=1, lat=37.66, lon=-121.87, taken_at=datetime(2026, 12, 22, 9, 30)
    )
    out = open_output(processor.process(images.jpeg(exif=exif)).jpeg)
    assert len(out.getexif()) == 0
    assert "exif" not in out.info
    assert "icc_profile" not in out.info


def test_icc_profile_is_dropped(processor: PhotoProcessor) -> None:
    out = open_output(processor.process(images.jpeg_with_icc()).jpeg)
    assert "icc_profile" not in out.info


def test_orientation_6_becomes_upright_portrait(processor: PhotoProcessor) -> None:
    # Edge case 11: a landscape sensor image tagged "rotate 90° clockwise".
    data = images.jpeg(40, 20, exif=images.make_exif(orientation=6))
    out = open_output(processor.process(data).jpeg)
    assert out.size == (20, 40)


def test_large_images_are_shrunk_to_the_longest_side(processor: PhotoProcessor) -> None:
    out = open_output(processor.process(images.jpeg(3200, 1600)).jpeg)
    assert out.size == (1600, 800)


def test_png_with_alpha_is_flattened_onto_white(processor: PhotoProcessor) -> None:
    out = open_output(processor.process(images.png_with_alpha()).jpeg)
    assert out.mode == "RGB"
    r, g, b = out.convert("RGB").getpixel((5, 5))  # type: ignore[misc]
    assert min(r, g, b) > 240


def test_webp_is_accepted(processor: PhotoProcessor) -> None:
    open_output(processor.process(images.webp()).jpeg)


def test_heic_is_accepted(processor: PhotoProcessor) -> None:
    # Edge case 6: the browser couldn't decode it, so the original arrives.
    open_output(processor.process(images.heic()).jpeg)


def test_gps_and_capture_time_are_read_from_the_original(processor: PhotoProcessor) -> None:
    exif = images.make_exif(
        lat=37.6624, lon=-121.8747, taken_at=datetime(2026, 12, 22, 9, 30), offset="-08:00"
    )
    facts = processor.process(images.jpeg(exif=exif)).exif
    assert facts.point is not None
    assert facts.point.lat == pytest.approx(37.6624, abs=1e-5)
    assert facts.point.lon == pytest.approx(-121.8747, abs=1e-5)
    assert facts.taken_at == datetime(2026, 12, 22, 17, 30, tzinfo=UTC)


def test_capture_time_without_offset_uses_the_town_time_zone(processor: PhotoProcessor) -> None:
    # July: Pacific Daylight Time, UTC-7.
    exif = images.make_exif(taken_at=datetime(2026, 7, 1, 12, 0))
    facts = processor.process(images.jpeg(exif=exif)).exif
    assert facts.taken_at == datetime(2026, 7, 1, 19, 0, tzinfo=UTC)
    assert facts.point is None


def test_heic_exif_is_read(processor: PhotoProcessor) -> None:
    exif = images.make_exif(lat=37.66, lon=-121.87, taken_at=datetime(2026, 12, 22, 9, 30))
    facts = processor.process(images.heic(exif=exif)).exif
    assert facts.point is not None
    assert facts.point.lat == pytest.approx(37.66, abs=1e-4)
    assert facts.point.lon == pytest.approx(-121.87, abs=1e-4)
    assert facts.taken_at == datetime(2026, 12, 22, 17, 30, tzinfo=UTC)


def test_no_exif_gives_empty_facts(processor: PhotoProcessor) -> None:
    facts = processor.process(images.png_with_alpha()).exif
    assert facts.point is None
    assert facts.taken_at is None


def test_garbage_exif_values_are_ignored(processor: PhotoProcessor) -> None:
    exif = images.make_exif()
    exif.get_ifd(0x8769)[images.DATETIME_ORIGINAL_TAG] = "not a date"
    exif.get_ifd(0x8825)[2] = (95.0, 0.0, 0.0)  # latitude 95° is impossible
    exif.get_ifd(0x8825)[1] = "N"
    exif.get_ifd(0x8825)[3] = "W"
    exif.get_ifd(0x8825)[4] = (121.0, 0.0, 0.0)
    facts = processor.process(images.jpeg(exif=exif)).exif
    assert facts.point is None
    assert facts.taken_at is None


def test_one_byte_over_the_limit_is_too_large(processor: PhotoProcessor) -> None:
    with pytest.raises(PhotoTooLarge):
        processor.process(b"\xff" * (LIMITS.max_bytes + 1))


def test_a_text_file_named_jpg_is_unsupported(processor: PhotoProcessor) -> None:
    with pytest.raises(UnsupportedPhoto):
        processor.process(b"This is not a photo at all.\n" * 20)


def test_gif_is_unsupported(processor: PhotoProcessor) -> None:
    with pytest.raises(UnsupportedPhoto):
        processor.process(images.gif())


def test_a_truncated_jpeg_is_unsupported(processor: PhotoProcessor) -> None:
    data = images.jpeg(400, 300, color="blue")
    with pytest.raises(UnsupportedPhoto) as err:
        processor.process(data[: len(data) // 2])
    assert err.value.reason == "decode_failed"


def test_a_corrupt_heic_is_unsupported(processor: PhotoProcessor) -> None:
    data = images.heic(64, 64)
    with pytest.raises(UnsupportedPhoto):
        processor.process(data[: len(data) // 2])


def test_pixel_limit_is_checked_from_the_header_before_decoding() -> None:
    small = PhotoProcessor(
        PhotoLimits(
            max_bytes=LIMITS.max_bytes,
            max_pixels=10_000,
            max_side_px=1600,
            jpeg_quality=85,
            tz=LIMITS.tz,
        )
    )
    data = images.jpeg(400, 300)
    # Truncated: a full decode would fail with "decode_failed", so "too_many_pixels" proves the
    # check ran on the header alone.
    with pytest.raises(UnsupportedPhoto) as err:
        small.process(data[: len(data) // 2])
    assert err.value.reason == "too_many_pixels"


def test_a_real_pixel_bomb_is_refused(processor: PhotoProcessor) -> None:
    # 9,000 x 5,000 = 45 MP of a single colour compresses to a few KB.
    bomb = images.encode(Image.new("1", (9000, 5000)), "PNG")
    assert len(bomb) < LIMITS.max_bytes
    with pytest.raises(UnsupportedPhoto) as err:
        processor.process(bomb)
    assert err.value.reason == "too_many_pixels"


def test_a_large_jpeg_is_decoded_at_reduced_scale(monkeypatch: pytest.MonkeyPatch) -> None:
    # The full-size bitmap must never be allocated: draft() shrinks before load() runs.
    from PIL import ImageFile

    sizes: list[tuple[int, int]] = []
    real_load = ImageFile.ImageFile.load

    def recording_load(self: ImageFile.ImageFile) -> object:
        sizes.append(self.size)
        return real_load(self)

    monkeypatch.setattr(ImageFile.ImageFile, "load", recording_load)
    out = PhotoProcessor(LIMITS).process(images.jpeg(4000, 3000))

    assert sizes and max(sizes[0]) < 4000
    assert max(open_output(out.jpeg).size) == 1600


def test_a_large_png_is_shrunk_to_the_max_side() -> None:
    out = PhotoProcessor(LIMITS).process(images.encode(Image.new("RGB", (4000, 3000)), "PNG"))
    assert max(open_output(out.jpeg).size) == 1600


def test_concurrent_decodes_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    from app.media import photo as photo_module

    limits = PhotoLimits(
        max_bytes=LIMITS.max_bytes,
        max_pixels=LIMITS.max_pixels,
        max_side_px=LIMITS.max_side_px,
        jpeg_quality=LIMITS.jpeg_quality,
        tz=LIMITS.tz,
        max_concurrent_decodes=1,
    )
    lock = threading.Lock()
    active = 0
    peak = 0
    real_flatten = photo_module._flatten

    def slow_flatten(image: Image.Image) -> Image.Image:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        threading.Event().wait(0.05)
        with lock:
            active -= 1
        return real_flatten(image)

    monkeypatch.setattr(photo_module, "_flatten", slow_flatten)
    data = images.jpeg()
    threads = [
        threading.Thread(target=PhotoProcessor(limits).process, args=(data,)) for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert peak == 1
