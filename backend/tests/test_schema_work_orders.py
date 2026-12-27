"""Migration 0009: `work_orders` and `work_order_llm_calls`, their CHECKs, indexes and triggers."""

import time
import uuid
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.maintenance import alembic_config
from app.db.session import make_engine

DECIDED = {"decided_by": "Sam", "decided_at": text("now()")}


def _insert_order(session: Session, **overrides: Any) -> uuid.UUID:
    fields: dict[str, Any] = {
        "incident_id": uuid.uuid4(),
        "incident_version": 1,
        "incident_report_count": 1,
        "status": "draft",
        "title": "Fallen tree — Maple St (1 report)",
        "description": "A tree is down.",
        "description_source": "template",
        "crew_type": "tree_crew",
    }
    fields.update(overrides)
    columns = ", ".join(fields)
    # Literal SQL values (now()) go in as written.
    rendered = []
    params: dict[str, Any] = {}
    for key, value in fields.items():
        if hasattr(value, "compile"):
            rendered.append(str(value))
        elif key in _JSON:
            rendered.append(f"CAST(:{key} AS jsonb)")
            params[key] = value
        else:
            rendered.append(f":{key}")
            params[key] = value
    inserted: uuid.UUID = session.execute(
        text(f"INSERT INTO work_orders ({columns}) VALUES ({', '.join(rendered)}) RETURNING id"),
        params,
    ).scalar_one()
    session.flush()
    return inserted


_JSON = frozenset({"equipment", "safety_notes", "edited_fields", "priority_reasons", "hazards"})


def _insert_call(session: Session, **overrides: Any) -> uuid.UUID:
    fields: dict[str, Any] = {
        "incident_id": uuid.uuid4(),
        "model": "gemini-3.5-flash-lite",
        "prompt_version": "wo-v1",
        "outcome": "succeeded",
    }
    fields.update(overrides)
    columns = ", ".join(fields)
    placeholders = ", ".join(f":{k}" for k in fields)
    inserted: uuid.UUID = session.execute(
        text(f"INSERT INTO work_order_llm_calls ({columns}) VALUES ({placeholders}) RETURNING id"),
        fields,
    ).scalar_one()
    session.flush()
    return inserted


def test_defaults(session: Session) -> None:
    order_id = _insert_order(session)
    row = session.execute(
        text(
            "SELECT version, drafted_at, created_at, updated_at, equipment, safety_notes, "
            "edited_fields, priority_reasons, hazards FROM work_orders WHERE id = :id"
        ),
        {"id": order_id},
    ).one()

    assert row.version == 0
    assert row.drafted_at is not None
    assert row.updated_at is not None
    assert row.equipment == []
    assert row.safety_notes == []
    assert row.edited_fields == []
    assert row.priority_reasons == []
    assert row.hazards == {}


def test_llm_call_defaults(session: Session) -> None:
    call_id = _insert_call(session)
    row = session.execute(
        text("SELECT gemini_calls, work_order_id FROM work_order_llm_calls WHERE id = :id"),
        {"id": call_id},
    ).one()
    assert row.gemini_calls == 1
    assert row.work_order_id is None


def test_a_second_active_draft_for_one_incident_is_rejected(session: Session) -> None:
    incident_id = uuid.uuid4()
    _insert_order(session, incident_id=incident_id)
    with pytest.raises(IntegrityError, match="idx_work_orders_incident_id_draft_unique"):
        _insert_order(session, incident_id=incident_id)


def test_a_new_draft_is_allowed_once_the_first_is_rejected(session: Session) -> None:
    incident_id = uuid.uuid4()
    _insert_order(
        session, incident_id=incident_id, status="rejected", rejection_reason="no", **DECIDED
    )
    _insert_order(session, incident_id=incident_id)


def test_two_approved_orders_are_allowed(session: Session) -> None:
    incident_id = uuid.uuid4()
    _insert_order(session, incident_id=incident_id, status="approved", **DECIDED)
    _insert_order(session, incident_id=incident_id, status="approved", **DECIDED)


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"status": "approved"}, "ck_work_orders_decision"),
        ({"status": "approved", "decided_at": text("now()")}, "ck_work_orders_decision"),
        ({"status": "rejected", **DECIDED}, "ck_work_orders_rejection_reason"),
        ({"rejection_reason": "nope"}, "ck_work_orders_rejection_reason"),
        ({"decided_by": "Sam"}, "ck_work_orders_decision"),
        ({"status": "sent", **DECIDED}, "ck_work_orders_status"),
        ({"description_source": "ollama"}, "ck_work_orders_description_source"),
        ({"description_source": "llm"}, "ck_work_orders_llm_fields"),
        ({"description_source": "llm", "description_model": "m"}, "ck_work_orders_llm_fields"),
        ({"description_model": "m", "prompt_version": "wo-v1"}, "ck_work_orders_llm_fields"),
        ({"damage_type": "earthquake"}, "ck_work_orders_damage_type"),
        ({"equipment": "{}"}, "ck_work_orders_lists"),
        ({"safety_notes": '"x"'}, "ck_work_orders_lists"),
        ({"edited_fields": "{}"}, "ck_work_orders_lists"),
        ({"priority_reasons": "{}"}, "ck_work_orders_lists"),
        ({"hazards": "[]"}, "ck_work_orders_lists"),
    ],
)
def test_bad_work_orders_are_rejected(
    session: Session, overrides: dict[str, Any], constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        _insert_order(session, **overrides)


def test_an_llm_order_with_its_model_and_prompt_is_accepted(session: Session) -> None:
    _insert_order(session, description_source="llm", description_model="m", prompt_version="wo-v1")


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"outcome": "x"}, "ck_work_order_llm_calls_outcome"),
        ({"gemini_calls": -1}, "ck_work_order_llm_calls_gemini_calls"),
    ],
)
def test_bad_llm_calls_are_rejected(
    session: Session, overrides: dict[str, Any], constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        _insert_call(session, **overrides)


@pytest.mark.parametrize("table", ["work_orders", "work_order_llm_calls"])
def test_updated_at_trigger_fires(session: Session, table: str) -> None:
    row_id = _insert_order(session) if table == "work_orders" else _insert_call(session)
    session.commit()
    before = session.execute(
        text(f"SELECT updated_at FROM {table} WHERE id = :id"), {"id": row_id}
    ).scalar_one()

    time.sleep(0.01)
    session.execute(text(f"UPDATE {table} SET deleted_at = NULL WHERE id = :id"), {"id": row_id})
    session.commit()
    after = session.execute(
        text(f"SELECT updated_at FROM {table} WHERE id = :id"), {"id": row_id}
    ).scalar_one()

    assert after > before


def test_downgrade_drops_both_tables(scratch_database_url: str) -> None:
    config = alembic_config(scratch_database_url)
    command.upgrade(config, "head")
    command.downgrade(config, "0008")

    engine: Engine = make_engine(scratch_database_url)
    try:
        with engine.connect() as conn:
            tables = set(
                conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                ).scalars()
            )
    finally:
        engine.dispose()
    assert not {"work_orders", "work_order_llm_calls"} & tables
    command.upgrade(config, "head")
