"""The merge test helpers produce the geometry and similarity they promise."""

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.merge.helpers import TOWN, metres_east, vector_with_similarity


@pytest.mark.parametrize("similarity", [0.5, 0.75, 0.9])
def test_vector_pair_has_the_cosine_similarity_in_pgvector(
    session: Session, similarity: float
) -> None:
    a, b = vector_with_similarity(similarity, seed=7)

    measured = session.execute(
        text("SELECT 1 - (CAST(:a AS vector) <=> CAST(:b AS vector))"),
        {"a": str(a), "b": str(b)},
    ).scalar_one()

    assert len(a) == len(b) == 768
    assert measured == pytest.approx(similarity, abs=1e-6)


def test_metres_east_is_that_far_on_the_ground(session: Session) -> None:
    east = metres_east(TOWN, 40)

    measured = session.execute(
        text(
            "SELECT ST_Distance("
            "ST_SetSRID(ST_MakePoint(:x1, :y1), 4326)::geography,"
            "ST_SetSRID(ST_MakePoint(:x2, :y2), 4326)::geography)"
        ),
        {"x1": TOWN.lon, "y1": TOWN.lat, "x2": east.lon, "y2": east.lat},
    ).scalar_one()

    assert measured == pytest.approx(40, abs=0.5)
