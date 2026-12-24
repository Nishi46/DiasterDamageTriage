import logging
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.enums import ExtractionErrorCode, ExtractionStatus
from app.domain.extraction_records import (
    EMBEDDING_RATE_LIMITED_KEY,
    NO_MODEL,
    SAVED_GENERATION_KEY,
    NewFailedExtraction,
    NewSucceededExtraction,
)
from app.extraction.schema import ExtractionOutput
from app.models.reports import Report, ReportExtraction
from app.repositories.extraction_repository import ExtractionRepository
from tests.extraction.fakes import VALID_OUTPUT, deterministic_vector
from tests.factories import make_extraction, make_report

EMBEDDING_MODEL = "gemini-embedding-001"
OUTPUT = ExtractionOutput.model_validate(VALID_OUTPUT)


def _report(session: Session, **overrides: Any) -> Report:
    report = make_report(**overrides)
    session.add(report)
    session.flush()
    return report


def _new(report_id: uuid.UUID, **overrides: Any) -> NewSucceededExtraction:
    fields: dict[str, Any] = {
        "report_id": report_id,
        "model": "gemini-2.5-flash",
        "prompt_version": "v1",
        "output": OUTPUT,
        "embedding": deterministic_vector("a"),
        "embedding_model": EMBEDDING_MODEL,
        "latency_ms": 1200,
        "gemini_calls": 1,
    }
    fields.update(overrides)
    return NewSucceededExtraction(**fields)


def _snapshot(session: Session, report_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(select(Report.__table__).where(Report.id == report_id)).one()
    return dict(row._mapping)


def test_load_report_input(session: Session) -> None:
    report = _report(session, text="Flooded underpass", photo_key="reports/x/photo.jpg")
    repo = ExtractionRepository(session)

    stored = repo.load_report(report.id)

    assert stored is not None
    assert stored.text == "Flooded underpass"
    assert stored.photo_key == "reports/x/photo.jpg"
    assert stored.content_hash == report.content_hash
    assert stored.deleted is False


def test_load_soft_deleted_report_says_so(session: Session) -> None:
    report = _report(session, deleted_at=datetime.now(UTC))

    stored = ExtractionRepository(session).load_report(report.id)

    assert stored is not None
    assert stored.deleted is True


def test_load_missing_report_is_none(session: Session) -> None:
    assert ExtractionRepository(session).load_report(uuid.uuid4()) is None


def test_insert_succeeded_stores_the_contract_fields(session: Session) -> None:
    report = _report(session)
    repo = ExtractionRepository(session)

    extraction_id = repo.insert_succeeded(_new(report.id))

    row = session.get(ReportExtraction, extraction_id)
    assert row is not None
    assert row.status == ExtractionStatus.SUCCEEDED
    assert row.damage_type == "fallen_tree"
    assert row.severity == "high"
    assert row.hazards == VALID_OUTPUT["hazards"]
    assert row.raw_output == VALID_OUTPUT
    assert row.gemini_calls == 1
    assert row.latency_ms == 1200
    assert row.embedding is not None
    assert len(row.embedding) == 768
    assert row.embedding_model == EMBEDDING_MODEL
    assert row.source_extraction_id is None


def test_succeeded_for_report_round_trips(session: Session) -> None:
    report = _report(session)
    repo = ExtractionRepository(session)
    extraction_id = repo.insert_succeeded(_new(report.id))

    found = repo.succeeded_for_report(report.id, "v1", EMBEDDING_MODEL)

    assert found is not None
    assert found.id == extraction_id
    assert found.root_id == extraction_id
    assert found.output == OUTPUT
    assert found.embedding == pytest.approx(deterministic_vector("a"))
    assert found.model == "gemini-2.5-flash"


def test_cache_miss_on_other_prompt_version(session: Session) -> None:
    report = _report(session)
    repo = ExtractionRepository(session)
    repo.insert_succeeded(_new(report.id))

    assert repo.succeeded_for_report(report.id, "v2", EMBEDDING_MODEL) is None
    assert repo.succeeded_for_content(report.content_hash, "v2", EMBEDDING_MODEL) is None


def test_cache_miss_on_other_embedding_model(session: Session) -> None:
    report = _report(session)
    repo = ExtractionRepository(session)
    repo.insert_succeeded(_new(report.id))

    assert repo.succeeded_for_report(report.id, "v1", "ollama/nomic-embed-text") is None
    assert repo.succeeded_for_content(report.content_hash, "v1", "ollama/nomic-embed-text") is None


def test_failed_rows_are_never_cache_hits(session: Session) -> None:
    report = _report(session)
    repo = ExtractionRepository(session)
    repo.insert_failed(
        NewFailedExtraction(
            report_id=report.id,
            model="gemini-2.5-flash",
            prompt_version="v1",
            error="INVALID_OUTPUT: bad",
            latency_ms=10,
            gemini_calls=2,
        )
    )

    assert repo.succeeded_for_report(report.id, "v1", EMBEDDING_MODEL) is None
    assert repo.succeeded_for_content(report.content_hash, "v1", EMBEDDING_MODEL) is None


def test_cache_hit_by_content_across_reports_returns_the_root(session: Session) -> None:
    first = _report(session, content_hash="same")
    second = _report(session, content_hash="same")
    third = _report(session, content_hash="same")
    repo = ExtractionRepository(session)
    root_id = repo.insert_succeeded(_new(first.id))
    repo.insert_succeeded(
        _new(second.id, gemini_calls=0, source_extraction_id=root_id, model="gemini-2.5-flash")
    )
    # Make the copy the newest row, so a naive lookup would return the copy.
    session.execute(
        update(ReportExtraction)
        .where(ReportExtraction.report_id == first.id)
        .values(created_at=datetime(2026, 1, 1, tzinfo=UTC))
    )

    hit = repo.succeeded_for_content("same", "v1", EMBEDDING_MODEL)

    assert hit is not None
    assert hit.root_id == root_id
    assert hit.report_id == second.id
    assert repo.succeeded_for_content(third.content_hash, "v1", EMBEDDING_MODEL) is not None


def test_insert_failed_stores_error_latency_and_raw_output(session: Session) -> None:
    report = _report(session)
    repo = ExtractionRepository(session)

    extraction_id = repo.insert_failed(
        NewFailedExtraction(
            report_id=report.id,
            model=NO_MODEL,
            prompt_version="v1",
            error="PHOTO_UNREADABLE: cannot identify image file",
            latency_ms=7,
            gemini_calls=0,
            raw_output={"raw_text": "x", "validation_errors": ["e"]},
        )
    )

    row = session.get(ReportExtraction, extraction_id)
    assert row is not None
    assert row.status == ExtractionStatus.FAILED
    assert row.model == "none"
    assert row.error == "PHOTO_UNREADABLE: cannot identify image file"
    assert row.latency_ms == 7
    assert row.damage_type is None
    assert row.embedding is None
    assert row.raw_output == {"raw_text": "x", "validation_errors": ["e"]}


def test_duplicate_succeeded_insert_raises_integrity_error(session: Session) -> None:
    report = _report(session)
    repo = ExtractionRepository(session)
    repo.insert_succeeded(_new(report.id))

    with pytest.raises(IntegrityError):
        repo.insert_succeeded(_new(report.id))


def test_current_for_report_is_the_newest_succeeded_row(session: Session) -> None:
    report = _report(session)
    session.add(
        make_extraction(
            report.id,
            prompt_version="v0",
            raw_output=VALID_OUTPUT,
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    )
    session.flush()
    repo = ExtractionRepository(session)
    newest = repo.insert_succeeded(_new(report.id))
    repo.insert_failed(
        NewFailedExtraction(
            report_id=report.id,
            model="m",
            prompt_version="v1",
            error="E",
            latency_ms=1,
            gemini_calls=0,
        )
    )

    current = repo.current_for_report(report.id)

    assert current is not None
    assert current.id == newest


def test_current_for_report_breaks_a_timestamp_tie_on_the_highest_id(session: Session) -> None:
    # Contracts R13: newest created_at, then id DESC, everywhere.
    report = _report(session)
    same_time = datetime(2026, 1, 1, tzinfo=UTC)
    low_id = uuid.UUID(int=1)
    high_id = uuid.UUID(int=2**128 - 1)
    for extraction_id, prompt_version in ((low_id, "v0"), (high_id, "v1")):
        session.add(
            make_extraction(
                report.id,
                id=extraction_id,
                prompt_version=prompt_version,
                raw_output=VALID_OUTPUT,
                created_at=same_time,
            )
        )
    session.flush()

    current = ExtractionRepository(session).current_for_report(report.id)

    assert current is not None
    assert current.id == high_id


def test_by_id(session: Session) -> None:
    report = _report(session)
    repo = ExtractionRepository(session)
    extraction_id = repo.insert_succeeded(_new(report.id))

    found = repo.by_id(extraction_id)

    assert found is not None
    assert found.output.damage_type == "fallen_tree"
    assert repo.by_id(uuid.uuid4()) is None


def test_reports_row_untouched(session: Session) -> None:
    report = _report(session)
    before = _snapshot(session, report.id)
    repo = ExtractionRepository(session)

    repo.load_report(report.id)
    extraction_id = repo.insert_succeeded(_new(report.id))
    repo.insert_failed(
        NewFailedExtraction(
            report_id=report.id,
            model="m",
            prompt_version="v1",
            error="E",
            latency_ms=1,
            gemini_calls=0,
        )
    )
    repo.succeeded_for_report(report.id, "v1", EMBEDDING_MODEL)
    repo.succeeded_for_content(report.content_hash, "v1", EMBEDDING_MODEL)
    repo.current_for_report(report.id)
    repo.by_id(extraction_id)
    session.flush()

    assert _snapshot(session, report.id) == before


def _saved_row(
    session: Session, report_id: uuid.UUID, *, error: str, saved: dict[str, Any]
) -> None:
    ExtractionRepository(session).insert_failed(
        NewFailedExtraction(
            report_id=report_id,
            model="gemini-2.5-flash",
            prompt_version="v1",
            error=error,
            latency_ms=900,
            gemini_calls=1,
            raw_output={SAVED_GENERATION_KEY: saved, EMBEDDING_RATE_LIMITED_KEY: True},
        )
    )
    session.flush()


@pytest.mark.parametrize(
    "prefix", [ExtractionErrorCode.DEFERRED, ExtractionErrorCode.EMBEDDING_FAILED]
)
def test_saved_generation_reuses_rows_the_embedding_stopped(
    session: Session, prefix: ExtractionErrorCode
) -> None:
    report = _report(session)
    _saved_row(session, report.id, error=f"{prefix}: Gemini 429", saved=VALID_OUTPUT)

    saved = ExtractionRepository(session).saved_generation(report.id, "v1")

    assert saved is not None
    assert saved.output == OUTPUT
    assert saved.model == "gemini-2.5-flash"


@pytest.mark.parametrize(
    "error",
    [
        f"{ExtractionErrorCode.INVALID_OUTPUT}: bad JSON",
        f"{ExtractionErrorCode.SAFETY_BLOCKED}: blocked",
        # The prefix must be the whole code, not just the start of one.
        "DEFERREDX: something else",
    ],
)
def test_saved_generation_ignores_rows_that_failed_for_other_reasons(
    session: Session, error: str
) -> None:
    report = _report(session)
    _saved_row(session, report.id, error=error, saved=VALID_OUTPUT)

    assert ExtractionRepository(session).saved_generation(report.id, "v1") is None


def test_saved_generation_that_no_longer_validates_is_skipped_with_a_warning(
    session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    report = _report(session)
    broken = {**VALID_OUTPUT, "damage_type": "meteor_strike"}
    _saved_row(
        session, report.id, error=f"{ExtractionErrorCode.DEFERRED}: Gemini 429", saved=broken
    )

    with caplog.at_level(logging.WARNING):
        saved = ExtractionRepository(session).saved_generation(report.id, "v1")

    assert saved is None
    assert str(report.id) in caplog.text
