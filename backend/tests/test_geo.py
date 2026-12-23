import pytest

from app.domain.geo import BBox, LonLat

TOWN = BBox(min_lon=-121.95, min_lat=37.61, max_lon=-121.80, max_lat=37.71)


def test_inside() -> None:
    assert TOWN.contains(LonLat(lon=-121.8747, lat=37.6624))


@pytest.mark.parametrize(
    ("lon", "lat"),
    [(-122.0, 37.66), (-121.7, 37.66), (-121.87, 37.5), (-121.87, 37.8)],
)
def test_outside(lon: float, lat: float) -> None:
    assert not TOWN.contains(LonLat(lon=lon, lat=lat))


@pytest.mark.parametrize(
    ("lon", "lat"),
    [(-121.95, 37.66), (-121.80, 37.66), (-121.87, 37.61), (-121.87, 37.71), (-121.95, 37.61)],
)
def test_edges_are_inclusive(lon: float, lat: float) -> None:
    assert TOWN.contains(LonLat(lon=lon, lat=lat))


def test_parse_bbox() -> None:
    assert BBox.parse("-121.95, 37.61,-121.80,37.71") == TOWN


def test_parse_lonlat() -> None:
    assert LonLat.parse("-121.8747,37.6624") == LonLat(lon=-121.8747, lat=37.6624)


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "1,2,3",
        "1,2,3,4,5",
        "a,b,c,d",
        "-121.80,37.61,-121.95,37.71",  # min_lon > max_lon
        "-121.95,37.71,-121.80,37.61",  # min_lat > max_lat
        "-121.95,37.61,-121.95,37.71",  # zero width
        "-200,37.61,-121.80,37.71",
        "-121.95,-91,-121.80,37.71",
        "nan,37.61,-121.80,37.71",
    ],
)
def test_bad_bbox_fails(raw: str) -> None:
    with pytest.raises(ValueError):
        BBox.parse(raw)


@pytest.mark.parametrize("raw", ["", "1", "1,2,3", "x,y", "181,0", "0,91", "inf,0"])
def test_bad_lonlat_fails(raw: str) -> None:
    with pytest.raises(ValueError):
        LonLat.parse(raw)


def test_constructor_validates_ranges() -> None:
    with pytest.raises(ValueError):
        LonLat(lon=0, lat=95)
