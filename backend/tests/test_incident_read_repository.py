import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.enums import (
    DamageType,
    ExtractionStatus,
    IncidentStatus,
    LocationSource,
)
from app.domain.incidents import (
    UNCLASSIFIED,
    IncidentCounts,
    IncidentFilter,
    IncidentSort,
    PriorityReason,
    SortDirection,
    SortField,
)
from app.models.incidents import Incident, IncidentReport
from app.repositories.incident_read_repository import IncidentReadRepository
from tests.factories import ReportSpec, default_raw_output, make_extraction, seed_incident

T0 = datetime(2026, 12, 22, 14, 0, tzinfo=UTC)
ALL_STATUSES = (IncidentStatus.OPEN, IncidentStatus.MERGED, IncidentStatus.CLOSED)


def _at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def _received(minutes: int) -> list[ReportSpec]:
    return [ReportSpec(received_at=_at(minutes))]


@pytest.fixture
def repo(session: Session) -> IncidentReadRepository:
    return IncidentReadRepository(session)


def _ids(rows: list[Incident]) -> list[uuid.UUID]:
    return [row.id for row in rows]


def _list_ids(
    repo: IncidentReadRepository,
    incident_filter: IncidentFilter | None = None,
    sort: IncidentSort | None = None,
    offset: int = 0,
    limit: int = 50,
) -> list[uuid.UUID]:
    page = repo.list(incident_filter or IncidentFilter(), sort or IncidentSort(), offset, limit)
    return [row.id for row in page.rows]


# --- task 10: filters, default sort, paging ---


def test_default_sort_is_priority_desc_with_unranked_last(
    session: Session, repo: IncidentReadRepository
) -> None:
    low = seed_incident(session, priority=10, reports=_received(0))
    unranked = seed_incident(session, priority=None, reports=_received(0))
    high = seed_incident(session, priority=90, reports=_received(0))
    medium = seed_incident(session, priority=50, reports=_received(0))
    session.commit()

    assert _list_ids(repo) == _ids([high, medium, low, unranked])


def test_priority_ties_break_by_oldest_active_report_then_id(
    session: Session, repo: IncidentReadRepository
) -> None:
    newer = seed_incident(session, priority=60, reports=_received(30))
    # Its oldest report is inactive, so its age comes from the 20-minute report.
    middle = seed_incident(
        session,
        priority=60,
        reports=[
            ReportSpec(received_at=_at(-100), active=False),
            ReportSpec(received_at=_at(20)),
        ],
    )
    oldest = seed_incident(
        session, priority=60, reports=[ReportSpec(received_at=_at(40)), *_received(10)]
    )
    twin_a = seed_incident(session, priority=60, reports=_received(50))
    twin_b = seed_incident(session, priority=60, reports=_received(50))
    session.commit()

    twins = sorted([twin_a.id, twin_b.id])
    assert _list_ids(repo) == [oldest.id, middle.id, newer.id, *twins]


def test_total_counts_every_match_regardless_of_paging(
    session: Session, repo: IncidentReadRepository
) -> None:
    for priority in (90, 80, 70, 60):
        seed_incident(session, priority=priority)
    session.commit()

    page = repo.list(IncidentFilter(), IncidentSort(), offset=0, limit=2)

    assert len(page.rows) == 2
    assert repo.counts(IncidentFilter()).total == 4


def test_pages_do_not_overlap(session: Session, repo: IncidentReadRepository) -> None:
    for priority in (90, 80, 70, 60):
        seed_incident(session, priority=priority)
    session.commit()

    first = _list_ids(repo, offset=0, limit=2)
    second = _list_ids(repo, offset=2, limit=2)

    assert len(first) == len(second) == 2
    assert not set(first) & set(second)


def test_merged_closed_and_soft_deleted_are_excluded_by_default(
    session: Session, repo: IncidentReadRepository
) -> None:
    open_one = seed_incident(session)
    seed_incident(session, status=IncidentStatus.MERGED)
    seed_incident(session, status=IncidentStatus.CLOSED)
    seed_incident(session, deleted_at=T0)
    session.commit()

    assert _list_ids(repo) == [open_one.id]


def test_status_filter(session: Session, repo: IncidentReadRepository) -> None:
    seed_incident(session)
    closed = seed_incident(session, status=IncidentStatus.CLOSED)
    session.commit()

    assert _list_ids(repo, IncidentFilter(statuses=(IncidentStatus.CLOSED,))) == [closed.id]
    assert len(_list_ids(repo, IncidentFilter(statuses=ALL_STATUSES))) == 2


def test_damage_type_filter(session: Session, repo: IncidentReadRepository) -> None:
    tree = seed_incident(session, damage_type=DamageType.FALLEN_TREE, priority=90)
    flood = seed_incident(session, damage_type=DamageType.FLOODING, priority=80)
    unclassified = seed_incident(session, damage_type=None, priority=70)
    session.commit()

    assert _list_ids(repo, IncidentFilter(damage_types=(DamageType.FLOODING,))) == [flood.id]
    assert _list_ids(repo, IncidentFilter(damage_types=(UNCLASSIFIED,))) == [unclassified.id]
    assert _list_ids(repo, IncidentFilter(damage_types=(UNCLASSIFIED, DamageType.FLOODING))) == [
        flood.id,
        unclassified.id,
    ]
    assert _list_ids(repo, IncidentFilter()) == [tree.id, flood.id, unclassified.id]


def test_min_priority_hides_unranked_unless_asked(
    session: Session, repo: IncidentReadRepository
) -> None:
    high = seed_incident(session, priority=75)
    medium = seed_incident(session, priority=40)
    seed_incident(session, priority=39)
    unranked = seed_incident(session, priority=None)
    session.commit()

    assert _list_ids(repo, IncidentFilter(min_priority=40)) == [high.id, medium.id]
    assert _list_ids(repo, IncidentFilter(min_priority=40, include_unranked=True)) == [
        high.id,
        medium.id,
        unranked.id,
    ]


def test_without_min_priority_unranked_are_included_last(
    session: Session, repo: IncidentReadRepository
) -> None:
    unranked = seed_incident(session, priority=None)
    ranked = seed_incident(session, priority=5)
    session.commit()

    assert _list_ids(repo, IncidentFilter(include_unranked=False)) == [ranked.id, unranked.id]


def test_filters_combine(session: Session, repo: IncidentReadRepository) -> None:
    match = seed_incident(session, damage_type=DamageType.FLOODING, priority=80)
    seed_incident(session, damage_type=DamageType.FLOODING, priority=20)
    seed_incident(session, damage_type=DamageType.FALLEN_TREE, priority=80)
    seed_incident(
        session, damage_type=DamageType.FLOODING, priority=80, status=IncidentStatus.CLOSED
    )
    session.commit()

    incident_filter = IncidentFilter(damage_types=(DamageType.FLOODING,), min_priority=70)

    assert _list_ids(repo, incident_filter) == [match.id]


def test_priority_ascending_still_puts_unranked_last(
    session: Session, repo: IncidentReadRepository
) -> None:
    unranked = seed_incident(session, priority=None)
    high = seed_incident(session, priority=90)
    low = seed_incident(session, priority=10)
    session.commit()

    sort = IncidentSort(field=SortField.PRIORITY, direction=SortDirection.ASC)

    assert _list_ids(repo, sort=sort) == [low.id, high.id, unranked.id]


@pytest.mark.parametrize("field", [SortField.CREATED_AT, SortField.UPDATED_AT])
def test_timestamp_sorts(session: Session, repo: IncidentReadRepository, field: SortField) -> None:
    first = seed_incident(session, created_at=_at(0), updated_at=_at(0))
    second = seed_incident(session, created_at=_at(5), updated_at=_at(5))
    session.commit()

    newest_first = IncidentSort(field=field, direction=SortDirection.DESC)
    oldest_first = IncidentSort(field=field, direction=SortDirection.ASC)

    assert _list_ids(repo, sort=newest_first) == [second.id, first.id]
    assert _list_ids(repo, sort=oldest_first) == [first.id, second.id]


def test_row_fields(session: Session, repo: IncidentReadRepository) -> None:
    reasons = [
        {"code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 30},
        {"code": "MULTIPLE_REPORTS", "label": "3 reports", "points": 15},
    ]
    incident = seed_incident(
        session, priority=82, reasons=reasons, radius_m=35.0, version=4, damage_type="flooding"
    )
    session.commit()

    row = repo.list(IncidentFilter(), IncidentSort(), 0, 50).rows[0]

    assert row.id == incident.id
    assert row.status is IncidentStatus.OPEN
    assert row.damage_type is DamageType.FLOODING
    assert row.priority == 82
    assert row.priority_reasons == (
        PriorityReason(code="ROAD_BLOCKED", label="Road is blocked", points=30),
        PriorityReason(code="MULTIPLE_REPORTS", label="3 reports", points=15),
    )
    assert row.centroid is not None
    assert (row.centroid.lat, row.centroid.lon) == pytest.approx((37.6624, -121.8747))
    assert row.radius_m == 35.0
    assert row.report_count == 1
    assert row.version == 4
    assert row.created_at.tzinfo is not None


# --- task 12: derived fields ---


def test_summary_follows_the_newest_active_report(
    session: Session, repo: IncidentReadRepository
) -> None:
    seed_incident(
        session,
        reports=[
            ReportSpec(
                received_at=_at(0), extraction_raw_output=default_raw_output(summary="First")
            ),
            ReportSpec(
                received_at=_at(9), extraction_raw_output=default_raw_output(summary="Newest")
            ),
            ReportSpec(
                received_at=_at(5), extraction_raw_output=default_raw_output(summary="Middle")
            ),
            ReportSpec(
                received_at=_at(20),
                extraction_raw_output=default_raw_output(summary="Unlinked"),
                active=False,
            ),
        ],
    )
    session.commit()

    assert repo.list(IncidentFilter(), IncidentSort(), 0, 50).rows[0].summary == "Newest"


def test_newer_failed_extraction_does_not_replace_the_succeeded_one(
    session: Session, repo: IncidentReadRepository
) -> None:
    incident = seed_incident(
        session,
        reports=[
            ReportSpec(
                extraction_created_at=_at(0),
                extraction_raw_output=default_raw_output(summary="Good", people_in_danger=True),
            )
        ],
    )
    report_id = _only_report_id(session, incident)
    session.add(
        make_extraction(
            report_id,
            status=ExtractionStatus.FAILED,
            raw_output=None,
            embedding=None,
            embedding_model=None,
            created_at=_at(10),
        )
    )
    session.commit()

    row = repo.list(IncidentFilter(), IncidentSort(), 0, 50).rows[0]

    assert row.summary == "Good"
    assert row.people_in_danger is True


def test_newest_succeeded_extraction_wins(session: Session, repo: IncidentReadRepository) -> None:
    incident = seed_incident(
        session,
        reports=[
            ReportSpec(
                extraction_created_at=_at(0),
                extraction_raw_output=default_raw_output(summary="Old", people_in_danger=True),
            )
        ],
    )
    session.add(
        make_extraction(
            _only_report_id(session, incident),
            raw_output=default_raw_output(summary="Rerun", people_in_danger=False),
            # A rerun needs a new prompt version: one succeeded row per (report, prompt, model).
            prompt_version="v2",
            created_at=_at(10),
        )
    )
    session.commit()

    row = repo.list(IncidentFilter(), IncidentSort(), 0, 50).rows[0]

    assert row.summary == "Rerun"
    assert row.people_in_danger is False


def test_no_extraction_means_no_summary(session: Session, repo: IncidentReadRepository) -> None:
    seed_incident(session, reports=[ReportSpec(extraction_status=None)])
    session.commit()

    row = repo.list(IncidentFilter(), IncidentSort(), 0, 50).rows[0]

    assert row.summary is None
    assert row.people_in_danger is False


def test_people_in_danger_ignores_unlinked_reports(
    session: Session, repo: IncidentReadRepository
) -> None:
    flagged = default_raw_output(people_in_danger=True)
    seed_incident(
        session, priority=90, reports=[ReportSpec(), ReportSpec(extraction_raw_output=flagged)]
    )
    seed_incident(
        session,
        priority=80,
        reports=[ReportSpec(), ReportSpec(extraction_raw_output=flagged, active=False)],
    )
    session.commit()

    rows = repo.list(IncidentFilter(), IncidentSort(), 0, 50).rows

    assert [row.people_in_danger for row in rows] == [True, False]


def test_location_source_is_the_most_precise_active_report(
    session: Session, repo: IncidentReadRepository
) -> None:
    seed_incident(
        session,
        reports=[
            ReportSpec(accuracy_m=50.0, source=LocationSource.EXIF),
            ReportSpec(accuracy_m=8.0, source=LocationSource.GPS),
            ReportSpec(accuracy_m=None, source=LocationSource.MANUAL),
            ReportSpec(accuracy_m=1.0, source=LocationSource.LANDMARK, active=False),
        ],
    )
    session.commit()

    row = repo.list(IncidentFilter(), IncidentSort(), 0, 50).rows[0]

    assert row.location_source is LocationSource.GPS


def test_unknown_accuracy_sorts_after_known(session: Session, repo: IncidentReadRepository) -> None:
    seed_incident(
        session,
        reports=[
            ReportSpec(accuracy_m=None, source=LocationSource.MANUAL),
            ReportSpec(accuracy_m=50.0, source=LocationSource.EXIF),
        ],
    )
    session.commit()

    row = repo.list(IncidentFilter(), IncidentSort(), 0, 50).rows[0]

    assert row.location_source is LocationSource.EXIF


def test_no_centroid_means_location_source_none(
    session: Session, repo: IncidentReadRepository
) -> None:
    seed_incident(
        session,
        centroid=None,
        radius_m=None,
        reports=[ReportSpec(location=None, accuracy_m=None, source=LocationSource.NONE)],
    )
    session.commit()

    row = repo.list(IncidentFilter(), IncidentSort(), 0, 50).rows[0]

    assert row.centroid is None
    assert row.location_source is LocationSource.NONE


# --- task 13: map ---


def test_map_leaves_out_incidents_without_a_centroid(
    session: Session, repo: IncidentReadRepository
) -> None:
    located = seed_incident(session, priority=10)
    seed_incident(session, priority=90, centroid=None)
    session.commit()

    result = repo.map(IncidentFilter(), cap=10)

    assert [row.id for row in result.rows] == [located.id]
    assert result.truncated is False
    point = result.rows[0]
    assert point.lat == pytest.approx(37.6624)
    assert point.lon == pytest.approx(-121.8747)
    assert point.radius_m == 25.0
    assert point.damage_type is DamageType.FALLEN_TREE
    assert point.report_count == 1


def test_map_cap_keeps_the_top_priorities(session: Session, repo: IncidentReadRepository) -> None:
    by_priority = {p: seed_incident(session, priority=p) for p in (10, 90, None, 50, 70)}
    session.commit()

    result = repo.map(IncidentFilter(), cap=3)

    assert [row.id for row in result.rows] == [by_priority[p].id for p in (90, 70, 50)]
    assert result.truncated is True


def test_map_exactly_at_the_cap_is_not_truncated(
    session: Session, repo: IncidentReadRepository
) -> None:
    for priority in (10, 20, 30):
        seed_incident(session, priority=priority)
    session.commit()

    result = repo.map(IncidentFilter(), cap=3)

    assert len(result.rows) == 3
    assert result.truncated is False


def test_map_applies_the_filter(session: Session, repo: IncidentReadRepository) -> None:
    flood = seed_incident(session, damage_type=DamageType.FLOODING)
    seed_incident(session, damage_type=DamageType.FALLEN_TREE)
    seed_incident(session, damage_type=DamageType.FLOODING, status=IncidentStatus.CLOSED)
    session.commit()

    result = repo.map(IncidentFilter(damage_types=(DamageType.FLOODING,)), cap=10)

    assert [row.id for row in result.rows] == [flood.id]


def _only_report_id(session: Session, incident: Incident) -> uuid.UUID:
    return session.scalars(
        select(IncidentReport.report_id).where(IncidentReport.incident_id == incident.id)
    ).one()


# --- task 11: counts behind the summary line ---


def test_counts_bands_add_up_to_total_and_ignore_paging(
    session: Session, repo: IncidentReadRepository
) -> None:
    for priority in (100, 70, 69, 40, 39, 0, None, None):
        seed_incident(session, priority=priority)
    seed_incident(session, priority=90, status=IncidentStatus.MERGED)
    session.commit()

    counts = repo.counts(IncidentFilter())

    assert (counts.high, counts.medium, counts.low, counts.not_ranked) == (2, 2, 2, 2)
    assert counts.total == 8
    assert counts.high + counts.medium + counts.low + counts.not_ranked == counts.total
    assert counts.not_ranked_hidden == 0
    assert counts.total == len(repo.list(IncidentFilter(), IncidentSort(), 0, 100).rows)


def test_counts_not_ranked_hidden_by_min_priority(
    session: Session, repo: IncidentReadRepository
) -> None:
    for priority in (80, 50, 10, None, None, None):
        seed_incident(session, priority=priority)
    seed_incident(session, priority=None, damage_type=DamageType.FLOODING)
    session.commit()
    trees = (DamageType.FALLEN_TREE,)

    hidden = repo.counts(IncidentFilter(damage_types=trees, min_priority=40))
    shown = repo.counts(IncidentFilter(damage_types=trees, min_priority=40, include_unranked=True))

    assert (hidden.total, hidden.not_ranked, hidden.not_ranked_hidden) == (2, 0, 3)
    assert (hidden.high, hidden.medium, hidden.low) == (1, 1, 0)
    assert (shown.total, shown.not_ranked, shown.not_ranked_hidden) == (5, 3, 0)


def test_counts_may_be_emergency_counts_flagged_incidents(
    session: Session, repo: IncidentReadRepository
) -> None:
    flagged = default_raw_output(people_in_danger=True)
    seed_incident(
        session, priority=90, reports=[ReportSpec(extraction_raw_output=flagged), ReportSpec()]
    )
    seed_incident(session, priority=None, reports=[ReportSpec(extraction_raw_output=flagged)])
    # The flag on an unlinked report doesn't count.
    seed_incident(
        session,
        priority=50,
        reports=[ReportSpec(), ReportSpec(extraction_raw_output=flagged, active=False)],
    )
    seed_incident(session, priority=20)
    session.commit()

    assert repo.counts(IncidentFilter()).may_be_emergency == 2
    assert repo.counts(IncidentFilter(min_priority=40)).may_be_emergency == 1


def test_counts_with_nothing_matching_are_zero(repo: IncidentReadRepository) -> None:
    counts = repo.counts(IncidentFilter())

    assert counts == IncidentCounts(
        total=0, high=0, medium=0, low=0, not_ranked=0, not_ranked_hidden=0, may_be_emergency=0
    )
