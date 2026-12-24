import io
import uuid
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import Actor, DamageType, EventKind, IncidentStatus
from app.managers.priority_manager import DefaultPriorityManager
from app.models.incidents import Incident, IncidentEvent
from app.priority.recompute import EXIT_INCOMPLETE, EXIT_RULES_ERROR, run
from app.priority.rules import DEFAULT_RULES_PATH, load_rules
from tests.factories import ReportSpec, default_raw_output, seed_incident

RULES = load_rules(DEFAULT_RULES_PATH)
MIN_CONFIDENCE = 0.4
LIVE_WIRE = default_raw_output(
    damage_type="downed_line",
    hazards={
        "road_blocked": False,
        "live_wire": True,
        "structure_hit": False,
        "vehicle_involved": False,
        "water_depth": "none",
    },
)


def _rules_file(tmp_path: Path, version: str, live_wire_points: int) -> Path:
    data: dict[str, Any] = yaml.safe_load(DEFAULT_RULES_PATH.read_text())
    data["version"] = version
    data["hazards"]["live_wire"]["points"] = live_wire_points
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


def _settings(rules_path: Path, **overrides: Any) -> Settings:
    return Settings(_env_file=None, priority_rules_path=rules_path, **overrides)


def _ranked(session: Session, **kwargs: Any) -> uuid.UUID:
    """An incident already ranked under the shipped v1 rules."""
    incident = seed_incident(session, **kwargs)
    DefaultPriorityManager(RULES, MIN_CONFIDENCE).recalculate(session, [incident.id])
    return incident.id


def _events(session: Session) -> list[IncidentEvent]:
    return list(
        session.scalars(
            select(IncidentEvent).where(IncidentEvent.kind == EventKind.STATUS_CHANGE.value)
        )
    )


def _run(settings: Settings, session_factory: sessionmaker[Session]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = run(settings, session_factory, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def test_only_changed_get_events(
    tmp_path: Path, session: Session, session_factory: sessionmaker[Session]
) -> None:
    wire = _ranked(
        session,
        damage_type=DamageType.DOWNED_LINE,
        reports=[ReportSpec(extraction_raw_output=LIVE_WIRE)],
    )
    tree = _ranked(session)
    session.commit()
    settings = _settings(_rules_file(tmp_path, "v2", live_wire_points=10))

    code, out, _ = _run(settings, session_factory)

    assert code == 0
    assert out.strip() == "rules v2: 2 open incidents, 1 changed"
    session.expire_all()
    (event,) = _events(session)
    assert event.incident_id == wire
    assert event.actor == Actor.SYSTEM
    assert event.evidence == {
        "reason": "rules_recomputed",
        "rules_version": "v2",
        "priority_from": 25 + 40 + 15,
        "priority_to": 25 + 10 + 15,
    }
    wire_row = session.get(Incident, wire)
    tree_row = session.get(Incident, tree)
    assert wire_row is not None and tree_row is not None
    assert wire_row.priority == 50
    assert wire_row.version == 1  # recomputing isn't a membership change
    assert tree_row.priority == 50


def test_events_record_rules_version_and_second_run_writes_none(
    tmp_path: Path, session: Session, session_factory: sessionmaker[Session]
) -> None:
    _ranked(
        session,
        damage_type=DamageType.DOWNED_LINE,
        reports=[ReportSpec(extraction_raw_output=LIVE_WIRE)],
    )
    session.commit()
    settings = _settings(_rules_file(tmp_path, "v3", live_wire_points=0))

    assert _run(settings, session_factory)[0] == 0
    code, out, _ = _run(settings, session_factory)

    assert code == 0
    assert out.strip() == "rules v3: 1 open incidents, 0 changed"
    assert [e.evidence["rules_version"] for e in _events(session)] == ["v3"]


def test_merged_and_closed_untouched(
    tmp_path: Path, session: Session, session_factory: sessionmaker[Session]
) -> None:
    merged = seed_incident(session, status=IncidentStatus.MERGED, priority=3)
    closed = seed_incident(session, status=IncidentStatus.CLOSED, priority=4)
    session.commit()

    code, out, _ = _run(_settings(DEFAULT_RULES_PATH), session_factory)

    assert code == 0
    assert out.strip() == "rules v1: 0 open incidents, 0 changed"
    session.expire_all()
    priorities = {r.id: r.priority for r in session.execute(select(Incident.id, Incident.priority))}
    assert priorities == {merged.id: 3, closed.id: 4}
    assert _events(session) == []


def test_week_one_null_incidents_get_ranked_with_an_event(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    incident = seed_incident(session, priority=None)
    session.commit()

    code, _, _ = _run(_settings(DEFAULT_RULES_PATH), session_factory)

    assert code == 0
    (event,) = _events(session)
    assert event.incident_id == incident.id
    assert event.evidence["priority_from"] is None
    assert event.evidence["priority_to"] == 50


def test_chunk_boundary_covers_everything(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    ids = {seed_incident(session).id for _ in range(5)}
    session.commit()

    code, out, _ = _run(
        _settings(DEFAULT_RULES_PATH, priority_recompute_chunk_size=2), session_factory
    )

    assert code == 0
    assert out.strip() == "rules v1: 5 open incidents, 5 changed"
    assert {e.incident_id for e in _events(session)} == ids


def test_max_chunks_reached_exits_incomplete(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    for _ in range(5):
        seed_incident(session)
    session.commit()
    settings = _settings(
        DEFAULT_RULES_PATH, priority_recompute_chunk_size=2, priority_recompute_max_chunks=2
    )

    code, out, err = _run(settings, session_factory)

    assert code == EXIT_INCOMPLETE
    assert "4 open incidents" in out
    assert "PRIORITY_RECOMPUTE_MAX_CHUNKS" in err
    assert len(_events(session)) == 4


def test_invalid_rules_exit_2_and_write_nothing(
    tmp_path: Path, session: Session, session_factory: sessionmaker[Session]
) -> None:
    seed_incident(session, priority=None)
    session.commit()
    bad = tmp_path / "rules.yaml"
    bad.write_text("version: v1\ncolour: red\n")

    code, out, err = _run(_settings(bad), session_factory)

    assert code == EXIT_RULES_ERROR == 2
    assert out == ""
    assert str(bad) in err
    assert _events(session) == []
    session.expire_all()
    assert session.scalar(select(Incident.priority)) is None
