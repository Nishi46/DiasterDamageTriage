"""The spec's goal: placing a report takes under 100 ms of database time at 500 reports.

The town is seeded with 500 placed reports by plain inserts, then 10 real `place` calls
are timed. The candidate search must use the spatial index on report locations; that check
is always strict. The wall-clock limit can be raised with PERF_MS_LIMIT on a loaded machine.
"""

import os
import random
import statistics
import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import DamageType
from app.domain.geo import LonLat
from app.domain.merge import MergeThresholds
from app.repositories.merge_repository import MergeRepository
from tests.factories import make_event, make_extraction, make_incident, make_link, make_report
from tests.merge.helpers import add_report, ewkt, make_manager, unit_vector

SEEDED_REPORTS = 500
TIMED_PLACEMENTS = 10
DEFAULT_MEDIAN_LIMIT_MS = 100
MS_PER_S = 1000
T0 = datetime(2026, 12, 1, 12, tzinfo=UTC)


def _town_points(count: int, seed: int) -> list[LonLat]:
    bbox = Settings(_env_file=None).town_bbox
    rng = random.Random(seed)
    return [
        LonLat(
            lon=rng.uniform(bbox.min_lon, bbox.max_lon), lat=rng.uniform(bbox.min_lat, bbox.max_lat)
        )
        for _ in range(count)
    ]


def _seed_town(session_factory: sessionmaker[Session]) -> None:
    types = list(DamageType)
    with session_factory() as session:
        for i, point in enumerate(_town_points(SEEDED_REPORTS, seed=1)):
            damage_type = types[i % len(types)].value
            report = make_report(location=ewkt(point), received_at=T0 - timedelta(minutes=i % 600))
            incident = make_incident(
                damage_type=damage_type, centroid=ewkt(point), radius_m=10.0, report_count=1
            )
            session.add_all([report, incident])
            session.flush()
            event = make_event(incident.id)
            session.add(event)
            session.flush()
            session.add_all(
                [
                    make_extraction(
                        report.id,
                        damage_type=damage_type,
                        embedding=unit_vector(i),
                        raw_output={"confidence": 0.9},
                    ),
                    make_link(
                        report_id=report.id, incident_id=incident.id, added_by_event_id=event.id
                    ),
                ]
            )
        session.commit()
    with session_factory() as session:
        session.execute(text("ANALYZE"))
        session.commit()


def _median_limit_s() -> float:
    return float(os.environ.get("PERF_MS_LIMIT", DEFAULT_MEDIAN_LIMIT_MS)) / MS_PER_S


def test_place_median_is_under_100_ms(session_factory: sessionmaker[Session]) -> None:
    _seed_town(session_factory)
    manager, _ = make_manager()
    timings: list[float] = []

    for i, point in enumerate(_town_points(TIMED_PLACEMENTS, seed=2)):
        with session_factory() as session:
            added = add_report(session, at=point, received_at=T0, embedding=unit_vector(10_000 + i))
            session.commit()
            started = time.perf_counter()
            manager.place(session, added.report_id, added.extraction_id)
            timings.append(time.perf_counter() - started)
            session.commit()

    assert statistics.median(timings) < _median_limit_s(), timings


def test_candidate_search_uses_the_location_index(session_factory: sessionmaker[Session]) -> None:
    _seed_town(session_factory)
    with session_factory() as session:
        added = add_report(session, received_at=T0, embedding=unit_vector(1))
        repo = MergeRepository(session)
        report = repo.placement_input(added.report_id, added.extraction_id)
        assert report is not None
        statement = MergeRepository.nearby_statement(
            report, MergeThresholds.from_settings(Settings(_env_file=None))
        )
        compiled = statement.compile(dialect=session.get_bind().dialect)

        plan = "\n".join(
            row[0]
            for row in session.connection().exec_driver_sql(
                f"EXPLAIN {compiled}", dict(compiled.params)
            )
        )

    assert "idx_reports_location" in plan, plan


def test_the_time_limit_defaults_to_100_ms_and_can_be_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PERF_MS_LIMIT", raising=False)
    assert _median_limit_s() == 0.100
    monkeypatch.setenv("PERF_MS_LIMIT", "250")
    assert _median_limit_s() == 0.250
