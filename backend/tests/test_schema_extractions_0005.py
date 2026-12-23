"""Migration 0005: gemini_calls and the one-succeeded-extraction rule."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.enums import ExtractionStatus
from app.models.reports import ReportExtraction
from tests.factories import make_extraction, make_report


def _insert(session: Session, row: object) -> None:
    session.add(row)
    session.flush()


def _report_id(session: Session) -> uuid.UUID:
    report = make_report()
    _insert(session, report)
    return report.id


def test_gemini_calls_defaults_to_zero(session: Session) -> None:
    extraction = make_extraction(_report_id(session))
    _insert(session, extraction)
    session.refresh(extraction)

    assert extraction.gemini_calls == 0


def test_negative_gemini_calls_is_rejected(session: Session) -> None:
    with pytest.raises(IntegrityError, match="ck_report_extractions_gemini_calls"):
        _insert(session, make_extraction(_report_id(session), gemini_calls=-1))


def test_duplicate_succeeded_rejected(session: Session) -> None:
    report_id = _report_id(session)
    _insert(session, make_extraction(report_id))

    with pytest.raises(IntegrityError, match="idx_report_extractions_succeeded_unique"):
        _insert(session, make_extraction(report_id))


def test_failed_row_next_to_a_succeeded_one_is_allowed(session: Session) -> None:
    report_id = _report_id(session)
    _insert(session, make_extraction(report_id))
    _insert(
        session,
        make_extraction(
            report_id,
            status=ExtractionStatus.FAILED,
            damage_type=None,
            severity=None,
            embedding=None,
            embedding_model=None,
            error="INVALID_OUTPUT: bad",
        ),
    )


def test_other_prompt_version_or_embedding_model_is_allowed(session: Session) -> None:
    report_id = _report_id(session)
    _insert(session, make_extraction(report_id))
    _insert(session, make_extraction(report_id, prompt_version="v2"))
    _insert(session, make_extraction(report_id, embedding_model="ollama/nomic-embed-text"))


def test_null_embedding_models_count_as_equal(session: Session) -> None:
    report_id = _report_id(session)
    _insert(session, make_extraction(report_id, embedding=None, embedding_model=None))

    with pytest.raises(IntegrityError, match="idx_report_extractions_succeeded_unique"):
        _insert(session, make_extraction(report_id, embedding=None, embedding_model=None))


def test_budget_index_exists(session: Session) -> None:
    definition = session.scalar(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = :name"),
        {"name": "idx_report_extractions_gemini_calls"},
    )

    assert definition is not None
    assert "WHERE (gemini_calls > 0)" in definition
    assert ReportExtraction.__tablename__ in definition
