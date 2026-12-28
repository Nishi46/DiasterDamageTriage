from collections import Counter

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.domain.enums import DamageType, EventKind, IncidentStatus
from app.extraction.schema import ExtractionOutput
from app.models.incidents import Incident, IncidentEvent, IncidentReport
from app.models.reports import Report, ReportExtraction
from app.priority.facts import MemberFacts, build_facts
from app.priority.rules import DEFAULT_RULES_PATH, load_rules
from app.priority.scoring import score
from app.scripts.seed import seed

SEED_REPORTS = 5
SEED_INCIDENTS = 3


def _count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def _row_counts(session: Session) -> dict[str, int]:
    return {
        model.__tablename__: _count(session, model)
        for model in (Report, ReportExtraction, Incident, IncidentEvent, IncidentReport)
    }


def test_seeds_an_empty_database(session: Session) -> None:
    inserted = seed(session)
    session.commit()

    assert _count(session, Report) == SEED_REPORTS
    assert _count(session, Incident) == SEED_INCIDENTS
    assert inserted == _row_counts(session)


def test_running_twice_creates_no_duplicates(session: Session) -> None:
    seed(session)
    session.commit()
    first = _row_counts(session)

    inserted_again = seed(session)
    session.commit()

    assert _row_counts(session) == first
    assert all(count == 0 for count in inserted_again.values())


def test_every_report_is_in_exactly_one_active_incident(session: Session) -> None:
    seed(session)
    session.commit()

    linked = session.scalars(
        select(IncidentReport.report_id).where(IncidentReport.deleted_at.is_(None))
    ).all()
    report_ids = session.scalars(select(Report.id)).all()

    assert Counter(linked) == Counter(report_ids)


def test_cached_report_count_matches_active_links(session: Session) -> None:
    seed(session)
    session.commit()

    for incident in session.scalars(select(Incident)):
        active_links = session.scalar(
            select(func.count())
            .select_from(IncidentReport)
            .where(
                IncidentReport.incident_id == incident.id,
                IncidentReport.deleted_at.is_(None),
            )
        )
        assert incident.report_count == active_links
        assert incident.status == IncidentStatus.OPEN


def test_links_point_at_create_or_merge_events_of_their_own_incident(session: Session) -> None:
    seed(session)
    session.commit()

    for link in session.scalars(select(IncidentReport)):
        event = session.get(IncidentEvent, link.added_by_event_id)
        assert event is not None
        assert event.incident_id == link.incident_id
        assert event.kind in {EventKind.CREATE, EventKind.MERGE}


def test_each_incident_starts_with_one_create_event(session: Session) -> None:
    seed(session)
    session.commit()

    for incident in session.scalars(select(Incident)):
        kinds = session.scalars(
            select(IncidentEvent.kind)
            .where(IncidentEvent.incident_id == incident.id)
            .order_by(IncidentEvent.created_at)
        ).all()
        assert kinds[0] == EventKind.CREATE
        assert kinds.count(EventKind.CREATE) == 1
        # Version counts membership changes: the create plus each merge.
        assert incident.version == len(kinds)


def test_merge_events_carry_evidence(session: Session) -> None:
    seed(session)
    session.commit()

    merges = session.scalars(
        select(IncidentEvent).where(IncidentEvent.kind == EventKind.MERGE)
    ).all()

    assert merges
    for event in merges:
        assert {"distance_m", "similarity", "time_gap_s"} <= set(event.evidence)


def test_every_report_has_a_location_in_the_view(session: Session) -> None:
    seed(session)
    session.commit()

    located = session.scalar(
        text("SELECT count(*) FROM report_effective_locations WHERE location IS NOT NULL")
    )

    assert located == SEED_REPORTS


def test_every_extraction_has_a_valid_raw_output(session: Session) -> None:
    seed(session)
    session.commit()

    for extraction in session.scalars(select(ReportExtraction)):
        output = ExtractionOutput.model_validate(extraction.raw_output)
        assert extraction.damage_type == output.damage_type
        assert extraction.severity == output.severity
        assert extraction.hazards == output.hazards.model_dump(mode="json")


def test_seeded_priorities_come_from_the_rules(session: Session) -> None:
    seed(session)
    session.commit()
    rules = load_rules(DEFAULT_RULES_PATH)

    seen: dict[str, int] = {}
    for incident in session.scalars(select(Incident)):
        members = [
            MemberFacts(
                report_id=link.report_id,
                output=ExtractionOutput.model_validate(
                    session.scalars(
                        select(ReportExtraction.raw_output).where(
                            ReportExtraction.report_id == link.report_id
                        )
                    ).one()
                ),
            )
            for link in session.scalars(
                select(IncidentReport).where(IncidentReport.incident_id == incident.id)
            )
        ]
        expected_priority, expected_reasons = score(
            build_facts(DamageType(str(incident.damage_type)), members, 0.4), rules
        )
        assert incident.priority == expected_priority
        assert [r["code"] for r in incident.priority_reasons] == [r.code for r in expected_reasons]
        seen[str(incident.damage_type)] = expected_priority

    # Fallen tree 10 + road blocked 25 + high 15 + 2 reports 3; flooding 15 + shallow 5 +
    # medium 8; downed line 25 + live wire 40 + high 15 + 2 reports 3.
    assert seen == {"fallen_tree": 53, "flooding": 28, "downed_line": 83}


def test_second_run_leaves_priorities_untouched(session: Session) -> None:
    seed(session)
    session.commit()
    first = {i.id: (i.priority, i.updated_at) for i in session.scalars(select(Incident))}

    seed(session)
    session.commit()
    session.expire_all()

    assert {i.id: (i.priority, i.updated_at) for i in session.scalars(select(Incident))} == first


def test_merge_events_name_the_reports_they_brought_in(session: Session) -> None:
    # The incident page's history counts evidence.report_ids, as a real merge writes it
    # ("Merged 1 report"); without it the line read "Merged 0 reports".
    seed(session)
    session.commit()

    merges = session.scalars(
        select(IncidentEvent).where(IncidentEvent.kind == EventKind.MERGE)
    ).all()
    assert merges
    for event in merges:
        linked = session.scalars(
            select(IncidentReport.report_id).where(IncidentReport.added_by_event_id == event.id)
        ).all()
        assert event.evidence["report_ids"] == [str(report_id) for report_id in linked]
