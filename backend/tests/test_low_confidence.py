"""D9: a succeeded extraction below EXTRACTION_MIN_CONFIDENCE is placed as unclassified.

The extraction ID still reaches placement, so the create event says `low_confidence`
(contracts R13), and the extraction row is stored exactly as the model returned it.
"""

import copy
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.extraction_records import NewSucceededExtraction
from app.domain.placement import is_low_confidence
from app.extraction.schema import ExtractionOutput
from app.managers.extraction_manager import ExtractionOutcome
from app.managers.incident_pipeline import DefaultIncidentPipeline
from app.managers.placement_protocols import IncidentPipeline
from app.models.incidents import Incident, IncidentEvent
from app.models.reports import ReportExtraction
from app.repositories.extraction_repository import ExtractionRepository
from app.worker.wiring import build_pipeline
from tests.extraction.fakes import (
    VALID_OUTPUT,
    FakeVisionModel,
    StandaloneMergeManager,
    UnrankedPriority,
    deterministic_vector,
)
from tests.extraction.harness import GEMINI, make_harness
from tests.factories import make_report

MIN_CONFIDENCE = 0.4


def _output(confidence: float) -> dict[str, Any]:
    output = copy.deepcopy(VALID_OUTPUT)
    output["confidence"] = confidence
    return output


def _pipeline() -> IncidentPipeline:
    return DefaultIncidentPipeline(
        StandaloneMergeManager(min_confidence=MIN_CONFIDENCE, priority=UnrankedPriority())
    )


def _placed(
    session: Session, confidence: float, pipeline: IncidentPipeline | None = None
) -> tuple[Incident, IncidentEvent]:
    report = make_report()
    session.add(report)
    session.flush()
    extraction_id = ExtractionRepository(session).insert_succeeded(
        NewSucceededExtraction(
            report_id=report.id,
            model=GEMINI,
            prompt_version="v1",
            output=ExtractionOutput.model_validate(_output(confidence)),
            embedding=deterministic_vector("x"),
            embedding_model="gemini-embedding-001",
            latency_ms=5,
            gemini_calls=1,
        )
    )

    result = (pipeline or _pipeline()).place_report(session, report.id, extraction_id)

    incident = session.get(Incident, result.incident_id)
    assert incident is not None
    event = session.scalars(
        select(IncidentEvent).where(IncidentEvent.incident_id == incident.id)
    ).one()
    return incident, event


def test_min_confidence_defaults_to_0_4() -> None:
    assert Settings(_env_file=None).extraction_min_confidence == 0.4


@pytest.mark.parametrize("value", [-0.1, 1.1])
def test_min_confidence_must_be_between_0_and_1(value: float) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, extraction_min_confidence=value)


@pytest.mark.parametrize(
    ("confidence", "expected"), [(0.1, True), (0.399, True), (0.4, False), (0.9, False)]
)
def test_below_the_threshold_is_low_confidence(confidence: float, expected: bool) -> None:
    assert is_low_confidence(confidence, MIN_CONFIDENCE) is expected


def test_low_confidence_is_placed_unclassified_with_evidence(session: Session) -> None:
    incident, event = _placed(session, 0.1)

    assert incident.damage_type is None
    assert event.kind == "create"
    assert event.evidence == {"reason": "low_confidence", "confidence": 0.1}


@pytest.mark.parametrize("confidence", [0.4, 0.86])
def test_threshold_and_above_keep_the_type(session: Session, confidence: float) -> None:
    incident, event = _placed(session, confidence)

    assert incident.damage_type == "fallen_tree"
    assert event.evidence == {"reason": "standalone_placeholder"}


def test_wiring_reads_the_threshold_from_settings(session: Session) -> None:
    settings = Settings(_env_file=None, extraction_min_confidence=0.9)

    incident, event = _placed(session, 0.86, build_pipeline(settings))

    assert incident.damage_type is None
    assert event.evidence["reason"] == "low_confidence"
    assert event.evidence["confidence"] == 0.86


def test_worker_stores_the_low_confidence_row_unchanged(
    session_factory: sessionmaker[Session],
) -> None:
    harness = make_harness(
        session_factory, model=FakeVisionModel([_output(0.1)], model_name=GEMINI)
    )
    report_id = harness.add_photo_report()

    result = harness.process(report_id)

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    with session_factory() as session:
        row = session.scalars(
            select(ReportExtraction).where(ReportExtraction.report_id == report_id)
        ).one()
        incident = session.get(Incident, result.incident_id)
        event = session.scalars(
            select(IncidentEvent).where(IncidentEvent.incident_id == result.incident_id)
        ).one()
    assert result.extraction_id == row.id
    assert row.raw_output == _output(0.1)
    assert row.damage_type == "fallen_tree"
    assert row.severity == VALID_OUTPUT["severity"]
    assert incident is not None
    assert incident.damage_type is None
    assert event.evidence == {"reason": "low_confidence", "confidence": 0.1}
