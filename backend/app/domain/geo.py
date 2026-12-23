"""Points and bounding boxes in WGS 84 (lon, lat order, like PostGIS and GeoJSON)."""

import math
from dataclasses import dataclass
from typing import Self


def _parse_floats(raw: str, count: int, what: str) -> list[float]:
    parts = [part.strip() for part in raw.split(",")]
    if len(parts) != count:
        raise ValueError(f"{what} needs {count} comma-separated numbers, got {raw!r}")
    try:
        return [float(part) for part in parts]
    except ValueError as err:
        raise ValueError(f"{what} must contain only numbers, got {raw!r}") from err


@dataclass(frozen=True, slots=True)
class LonLat:
    lon: float
    lat: float

    def __post_init__(self) -> None:
        if not (math.isfinite(self.lon) and -180 <= self.lon <= 180):
            raise ValueError(f"Longitude must be between -180 and 180, got {self.lon}")
        if not (math.isfinite(self.lat) and -90 <= self.lat <= 90):
            raise ValueError(f"Latitude must be between -90 and 90, got {self.lat}")

    @classmethod
    def parse(cls, raw: str) -> Self:
        """Parse "lon,lat"."""
        lon, lat = _parse_floats(raw, 2, "A point")
        return cls(lon=lon, lat=lat)


@dataclass(frozen=True, slots=True)
class BBox:
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float

    def __post_init__(self) -> None:
        LonLat(lon=self.min_lon, lat=self.min_lat)
        LonLat(lon=self.max_lon, lat=self.max_lat)
        if self.min_lon >= self.max_lon or self.min_lat >= self.max_lat:
            raise ValueError("A bounding box needs min_lon < max_lon and min_lat < max_lat")

    @classmethod
    def parse(cls, raw: str) -> Self:
        """Parse "min_lon,min_lat,max_lon,max_lat"."""
        min_lon, min_lat, max_lon, max_lat = _parse_floats(raw, 4, "A bounding box")
        return cls(min_lon=min_lon, min_lat=min_lat, max_lon=max_lon, max_lat=max_lat)

    def contains(self, point: LonLat) -> bool:
        """Edges count as inside."""
        return (
            self.min_lon <= point.lon <= self.max_lon and self.min_lat <= point.lat <= self.max_lat
        )

    def as_list(self) -> list[float]:
        return [self.min_lon, self.min_lat, self.max_lon, self.max_lat]
