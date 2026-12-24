"""SQL pieces that more than one repository uses, defined once.

- `effective_locations`: the `report_effective_locations` view. Every report location is
  read through it (contract R4), never from `reports.location`.
- `geography_point`: a `LonLat` as a PostGIS geography point.
- `CURRENT_EXTRACTION_ORDER`: which succeeded extraction is a report's current one (R13).
"""

from typing import Any, Final

from geoalchemy2 import Geography
from sqlalchemy import Float, Text, cast, column, func, table

from app.domain.geo import LonLat
from app.models.reports import ReportExtraction

WGS84_SRID: Final = 4326


def _geography_point_type() -> Geography:
    return Geography(geometry_type="POINT", srid=WGS84_SRID)


# The view has no ORM model (migration 0004 defines it; Feature 13 replaces it).
effective_locations = table(
    "report_effective_locations",
    column("report_id"),
    column("location", _geography_point_type()),
    column("accuracy_m", Float),
    column("source", Text),
)


def geography_point(point: LonLat) -> Any:
    return cast(
        func.ST_SetSRID(func.ST_MakePoint(point.lon, point.lat), WGS84_SRID),
        _geography_point_type(),
    )


# Newest `created_at` first; rows that share a timestamp go to the highest `id`.
CURRENT_EXTRACTION_ORDER: Final = (
    ReportExtraction.created_at.desc(),
    ReportExtraction.id.desc(),
)
