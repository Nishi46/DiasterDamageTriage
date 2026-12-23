from geoalchemy2 import Geography
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import TIMESTAMP

UUID_DEFAULT = text("uuid_generate_v4()")
NOW = text("now()")
EMPTY_OBJECT = text("'{}'::jsonb")
EMPTY_ARRAY = text("'[]'::jsonb")

EMBEDDING_DIMENSIONS = 768

TIMESTAMPTZ = TIMESTAMP(timezone=True)


def wgs84_point() -> Geography:
    # The partial GIST indexes are created by the migrations, so GeoAlchemy2 must not add its own.
    return Geography(geometry_type="POINT", srid=4326, spatial_index=False)
