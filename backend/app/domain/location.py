"""Which location a report is stored with (intake requirements 7 and 8).

Order: the client's GPS fix (any accuracy, kept as reported) or map pin; otherwise the photo's
EXIF point when it's inside the town and fresh; otherwise none. A GPS fix or pin outside the
town is rejected; an EXIF point outside it is only ignored, because photos travel.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.domain.enums import LocationSource
from app.domain.geo import BBox, LonLat

CLIENT_LOCATION_SOURCES = frozenset(
    {LocationSource.GPS, LocationSource.MANUAL, LocationSource.NONE}
)


class OutsideServiceArea(Exception):
    """The resident's GPS fix or pin is outside the town's bounding box."""


@dataclass(frozen=True, slots=True)
class ClientLocation:
    source: LocationSource
    point: LonLat | None = None
    accuracy_m: float | None = None


@dataclass(frozen=True, slots=True)
class ExifFacts:
    point: LonLat | None = None
    taken_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class LocationRules:
    bbox: BBox
    manual_pin_accuracy_m: float
    exif_max_age: timedelta
    exif_assumed_accuracy_m: float


@dataclass(frozen=True, slots=True)
class ResolvedLocation:
    point: LonLat | None
    accuracy_m: float | None
    source: LocationSource


NO_LOCATION = ResolvedLocation(point=None, accuracy_m=None, source=LocationSource.NONE)


def _check_client(client: ClientLocation) -> None:
    if client.source not in CLIENT_LOCATION_SOURCES:
        raise ValueError(f"The client can't send location_source={client.source}")
    if client.source is LocationSource.NONE and client.point is not None:
        raise ValueError("location_source=none can't carry coordinates")
    if client.source is not LocationSource.NONE and client.point is None:
        raise ValueError(f"location_source={client.source} needs coordinates")
    if client.source is LocationSource.GPS and client.accuracy_m is None:
        raise ValueError("location_source=gps needs accuracy_m")


def _usable_exif(exif: ExifFacts, received_at: datetime, rules: LocationRules) -> LonLat | None:
    if exif.point is None or exif.taken_at is None:
        return None
    if not rules.bbox.contains(exif.point):
        return None
    if abs(received_at - exif.taken_at) > rules.exif_max_age:
        return None
    return exif.point


def resolve_location(
    client: ClientLocation, exif: ExifFacts, *, received_at: datetime, rules: LocationRules
) -> ResolvedLocation:
    _check_client(client)
    if client.point is not None:
        if not rules.bbox.contains(client.point):
            raise OutsideServiceArea
        if client.source is LocationSource.MANUAL:
            return ResolvedLocation(client.point, rules.manual_pin_accuracy_m, client.source)
        return ResolvedLocation(client.point, client.accuracy_m, client.source)

    exif_point = _usable_exif(exif, received_at, rules)
    if exif_point is not None:
        return ResolvedLocation(exif_point, rules.exif_assumed_accuracy_m, LocationSource.EXIF)
    return NO_LOCATION
