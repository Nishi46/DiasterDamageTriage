from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import LocationSource
from app.domain.geo import BBox, LonLat
from app.domain.location import (
    ClientLocation,
    ExifFacts,
    LocationRules,
    OutsideServiceArea,
    ResolvedLocation,
    resolve_location,
)

RULES = LocationRules(
    bbox=BBox(min_lon=-121.95, min_lat=37.61, max_lon=-121.80, max_lat=37.71),
    manual_pin_accuracy_m=30,
    exif_max_age=timedelta(hours=48),
    exif_assumed_accuracy_m=50,
)
RECEIVED = datetime(2026, 12, 22, 18, 0, tzinfo=UTC)
IN_TOWN = LonLat(lon=-121.8747, lat=37.6624)
ELSEWHERE = LonLat(lon=-122.4194, lat=37.7749)
NO_CLIENT = ClientLocation(source=LocationSource.NONE)
NO_EXIF = ExifFacts()


def resolve(client: ClientLocation, exif: ExifFacts = NO_EXIF) -> ResolvedLocation:
    return resolve_location(client, exif, received_at=RECEIVED, rules=RULES)


def test_good_gps_is_used_with_its_accuracy() -> None:
    result = resolve(ClientLocation(LocationSource.GPS, IN_TOWN, 12))
    assert result == ResolvedLocation(IN_TOWN, 12, LocationSource.GPS)


def test_poor_gps_is_kept_with_its_real_accuracy() -> None:
    # Edge case 3: the resident skipped the pin after an 800 m fix.
    result = resolve(ClientLocation(LocationSource.GPS, IN_TOWN, 800))
    assert result == ResolvedLocation(IN_TOWN, 800, LocationSource.GPS)


def test_gps_beats_exif() -> None:
    exif = ExifFacts(point=ELSEWHERE, taken_at=RECEIVED)
    result = resolve(ClientLocation(LocationSource.GPS, IN_TOWN, 12), exif)
    assert result.source is LocationSource.GPS


def test_manual_pin_accuracy_is_forced() -> None:
    # Edge case 1: denied GPS, the resident moved the map.
    result = resolve(ClientLocation(LocationSource.MANUAL, IN_TOWN, 3))
    assert result == ResolvedLocation(IN_TOWN, 30, LocationSource.MANUAL)


def test_manual_pin_without_accuracy_is_fine() -> None:
    result = resolve(ClientLocation(LocationSource.MANUAL, IN_TOWN))
    assert result.accuracy_m == 30


@pytest.mark.parametrize("source", [LocationSource.GPS, LocationSource.MANUAL])
def test_gps_or_pin_outside_the_box_is_rejected(source: LocationSource) -> None:
    with pytest.raises(OutsideServiceArea):
        resolve(ClientLocation(source, ELSEWHERE, 10))


def test_fresh_in_town_exif_is_used_when_nothing_else_is_sent() -> None:
    exif = ExifFacts(point=IN_TOWN, taken_at=RECEIVED - timedelta(hours=2))
    assert resolve(NO_CLIENT, exif) == ResolvedLocation(IN_TOWN, 50, LocationSource.EXIF)


def test_exif_exactly_at_the_age_limit_is_used() -> None:
    exif = ExifFacts(point=IN_TOWN, taken_at=RECEIVED - timedelta(hours=48))
    assert resolve(NO_CLIENT, exif).source is LocationSource.EXIF


def test_exif_from_the_future_within_the_limit_is_used() -> None:
    # The window is |received_at - taken_at|; a camera clock a little ahead still counts.
    exif = ExifFacts(point=IN_TOWN, taken_at=RECEIVED + timedelta(hours=1))
    assert resolve(NO_CLIENT, exif).source is LocationSource.EXIF


def test_stale_exif_is_not_used() -> None:
    # Edge case 4: taken three days ago.
    exif = ExifFacts(point=IN_TOWN, taken_at=RECEIVED - timedelta(days=3))
    assert resolve(NO_CLIENT, exif) == ResolvedLocation(None, None, LocationSource.NONE)


def test_exif_outside_town_is_ignored_not_rejected() -> None:
    # Edge case 5.
    exif = ExifFacts(point=ELSEWHERE, taken_at=RECEIVED)
    assert resolve(NO_CLIENT, exif).source is LocationSource.NONE


def test_exif_without_a_capture_time_is_not_used() -> None:
    exif = ExifFacts(point=IN_TOWN, taken_at=None)
    assert resolve(NO_CLIENT, exif).source is LocationSource.NONE


def test_nothing_at_all_is_none() -> None:
    # Edge case 12.
    assert resolve(NO_CLIENT) == ResolvedLocation(None, None, LocationSource.NONE)


@pytest.mark.parametrize(
    "client",
    [
        ClientLocation(LocationSource.EXIF, IN_TOWN, 10),
        ClientLocation(LocationSource.LANDMARK, IN_TOWN, 10),
        ClientLocation(LocationSource.GPS, None, 10),
        ClientLocation(LocationSource.GPS, IN_TOWN, None),
        ClientLocation(LocationSource.MANUAL, None),
        ClientLocation(LocationSource.NONE, IN_TOWN),
    ],
)
def test_impossible_client_locations_are_programming_errors(client: ClientLocation) -> None:
    # The schema (task 18) rejects these before the manager sees them.
    with pytest.raises(ValueError):
        resolve(client)
