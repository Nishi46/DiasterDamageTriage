"""The worker end to end: real queue, real database, fake model providers."""

import copy
import re
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import ExtractionMode, JobStatus
from app.extraction.providers.base import ModelRateLimited
from app.models.incidents import Incident, IncidentReport
from app.models.queue_jobs import QueueJob
from app.models.reports import ReportExtraction
from app.queue.backoff import backoff
from app.queue.postgres import PostgresQueue
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.worker.main import Worker
from app.worker.wiring import Providers, build_worker
from tests.extraction.fakes import VALID_OUTPUT, FakeEmbedder, FakeVisionModel, MemoryMediaStore
from tests.extraction.harness import GEMINI, make_harness
from tests.factories import make_report

APP_EXTRACTION = Path(__file__).resolve().parent.parent / "app" / "extraction"


def _settings(**overrides: Any) -> Settings:
    fields: dict[str, Any] = {
        "gemini_api_key": "test-key",
        "worker_id": "worker-e2e",
        "worker_concurrency": 4,
    }
    fields.update(overrides)
    return Settings(_env_file=None, **fields)


class Rig:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        settings: Settings,
        model: FakeVisionModel | None = None,
        embedder: FakeEmbedder | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.model = model or FakeVisionModel(model_name=GEMINI)
        self.embedder = embedder or FakeEmbedder()
        self.queue = PostgresQueue(session_factory, settings)
        self.worker: Worker = build_worker(
            settings,
            session_factory=session_factory,
            providers=Providers(vision=self.model, embedder=self.embedder),
            media=MemoryMediaStore(),
        )

    def submit(self, **report_fields: Any) -> uuid.UUID:
        """As Feature 2 does: the report and its job in one transaction."""
        with self.session_factory() as session:
            report = make_report(**report_fields)
            session.add(report)
            session.flush()
            self.queue.enqueue(
                session, EXTRACT_REPORT_TOPIC, {"report_id": str(report.id)}, str(report.id)
            )
            session.commit()
            return report.id

    def run_until_idle(self) -> None:
        while self.worker.run_once():
            assert self.worker.drain(timeout_s=30)
        assert self.worker.drain(timeout_s=30)

    def job(self, report_id: uuid.UUID) -> QueueJob:
        with self.session_factory() as session:
            return session.scalars(
                select(QueueJob).where(QueueJob.dedupe_key == str(report_id))
            ).one()

    def make_due(self) -> None:
        with self.session_factory() as session:
            session.execute(update(QueueJob).values(run_at=func.now()))
            session.commit()

    def count(self, model: type, *where: Any) -> int:
        with self.session_factory() as session:
            return session.scalar(select(func.count()).select_from(model).where(*where)) or 0

    def close(self) -> None:
        self.worker.close()


@pytest.fixture
def rigs() -> Any:
    made: list[Rig] = []
    yield made
    for rig in made:
        rig.close()


def test_intake_to_done(session_factory: sessionmaker[Session], rigs: list[Rig]) -> None:
    rig = Rig(session_factory, _settings())
    rigs.append(rig)
    report_id = rig.submit()

    rig.run_until_idle()

    assert rig.job(report_id).status == JobStatus.DONE
    assert rig.count(ReportExtraction, ReportExtraction.status == "succeeded") == 1
    assert rig.count(IncidentReport, IncidentReport.report_id == report_id) == 1
    assert rig.count(Incident) == 1


def test_replay_mini_storm_zero_calls(
    session_factory: sessionmaker[Session], rigs: list[Rig], tmp_path: Path
) -> None:
    # Replays from the database cache only (an empty JSONL cache directory): first record
    # 50 distinct reports live, then replay 50 resubmissions of the same content.
    recorder = make_harness(session_factory)
    hashes = [f"storm-{i}" for i in range(50)]
    for content_hash in hashes:
        recorder.process(recorder.add_report(content_hash=content_hash))
    assert len(recorder.model.calls) == 50

    rig = Rig(
        session_factory,
        _settings(extraction_mode=ExtractionMode.REPLAY, replay_cache_dir=tmp_path),
    )
    rigs.append(rig)
    replayed = [rig.submit(content_hash=content_hash) for content_hash in hashes]

    rig.run_until_idle()

    assert [rig.job(report_id).status for report_id in replayed] == [JobStatus.DONE] * 50
    assert rig.model.calls == []
    assert rig.embedder.calls == []
    # The real merge engine merges each resubmission into its original's incident, so
    # count links, not incidents: no report is lost and none is placed twice.
    with session_factory() as session:
        links = dict(
            session.execute(
                select(IncidentReport.report_id, func.count())
                .where(IncidentReport.deleted_at.is_(None))
                .group_by(IncidentReport.report_id)
            ).all()
        )
    assert len(links) == 100
    assert set(links.values()) == {1}


def test_final_failure_marks_job_failed_with_unclassified_incident(
    session_factory: sessionmaker[Session], rigs: list[Rig]
) -> None:
    bad = {**copy.deepcopy(VALID_OUTPUT), "damage_type": "earthquake"}
    rig = Rig(
        session_factory,
        _settings(queue_max_attempts=2),
        model=FakeVisionModel(["{bad", bad, "{bad", bad], model_name=GEMINI),
    )
    rigs.append(rig)
    report_id = rig.submit()

    rig.run_until_idle()
    assert rig.job(report_id).status == JobStatus.PENDING
    assert rig.count(Incident) == 0
    rig.make_due()
    rig.run_until_idle()

    job = rig.job(report_id)
    assert job.status == JobStatus.FAILED
    assert job.last_error is not None
    assert job.last_error.startswith("INVALID_OUTPUT: ")
    assert rig.count(ReportExtraction, ReportExtraction.status == "failed") == 2
    assert rig.count(Incident, Incident.damage_type.is_(None)) == 1
    assert rig.count(IncidentReport, IncidentReport.report_id == report_id) == 1


def test_429_without_fallback_reschedules_with_backoff(
    session_factory: sessionmaker[Session], rigs: list[Rig]
) -> None:
    settings = _settings()
    rig = Rig(
        session_factory,
        settings,
        model=FakeVisionModel([ModelRateLimited("Gemini 429", model=GEMINI)], model_name=GEMINI),
    )
    rigs.append(rig)
    report_id = rig.submit()

    rig.run_until_idle()

    job = rig.job(report_id)
    assert job.status == JobStatus.PENDING
    assert job.attempts == 1
    assert job.last_error is not None
    assert job.last_error.startswith("NO_MODEL_AVAILABLE: ")
    with session_factory() as session:
        delay = session.scalar(select(QueueJob.run_at - func.now()))
    assert delay is not None
    expected = timedelta(seconds=backoff(1, settings))
    assert expected - timedelta(seconds=5) < delay <= expected


def test_no_sleep_in_extraction_code() -> None:
    # Retries wait in the queue (run_at), never in a worker thread.
    offenders = [
        str(path.relative_to(APP_EXTRACTION))
        for path in APP_EXTRACTION.rglob("*.py")
        if re.search(r"\btime\.sleep\b|\bsleep\(", path.read_text())
    ]
    assert offenders == []
