"""Replay mode's second tier: the committed JSONL cache after the database (contracts R5)."""

import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, WorkerSettingsError
from app.domain.content_hash import content_hash
from app.domain.enums import ExtractionErrorCode, ExtractionMode, JobStatus
from app.extraction.replay_cache import ReplayCache, cache_file_name
from app.managers.extraction_manager import JOB_ENDING_ERROR_CODES, ExtractionOutcome
from app.models.incidents import Incident, IncidentReport
from app.models.queue_jobs import QueueJob
from app.models.reports import ReportExtraction
from app.queue.postgres import PostgresQueue
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.worker import wiring
from app.worker.main import Worker
from tests.extraction.fakes import (
    VALID_OUTPUT,
    FakeEmbedder,
    FakeVisionModel,
    MemoryMediaStore,
    deterministic_vector,
)
from tests.extraction.harness import Harness, make_harness
from tests.factories import make_report

RECORDED_MODEL = "gemini-recorded"
EMBEDDING_MODEL = "gemini-embedding-001"
PROMPT = "v1"
TEXT = "Large oak down across Maple St"
HASH = content_hash(TEXT, None, None)
RECORDED_LATENCY_MS = 1234


def cache_line(content: str = HASH, **overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "content_hash": content,
        "model": RECORDED_MODEL,
        "prompt_version": PROMPT,
        "output": {**VALID_OUTPUT, "severity": "medium"},
        "embedding": deterministic_vector(content),
        "embedding_model": EMBEDDING_MODEL,
        "latency_ms": RECORDED_LATENCY_MS,
        "recorded_at": "2026-12-20T10:00:00Z",
    }
    data.update(overrides)
    return data


def write_cache(directory: Path, *lines: dict[str, Any]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / cache_file_name(RECORDED_MODEL, PROMPT)
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return directory


def load_cache(directory: Path) -> ReplayCache:
    return ReplayCache.load(
        directory, prompt_version=PROMPT, model=RECORDED_MODEL, embedding_model=EMBEDDING_MODEL
    )


def rows(session_factory: sessionmaker[Session]) -> list[ReportExtraction]:
    with session_factory() as session:
        return list(session.scalars(select(ReportExtraction).order_by(ReportExtraction.created_at)))


@pytest.fixture
def replay(session_factory: sessionmaker[Session], tmp_path: Path) -> Harness:
    cache = load_cache(write_cache(tmp_path / "cache", cache_line()))
    return make_harness(session_factory, mode=ExtractionMode.REPLAY, replay_cache=cache)


def test_a_jsonl_hit_writes_a_recorded_row_and_places_it(
    replay: Harness, session_factory: sessionmaker[Session]
) -> None:
    report_id = replay.add_report(text=TEXT, content_hash=HASH)

    result = replay.process(report_id)

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    assert result.incident_id is not None
    assert replay.model.calls == []
    assert replay.embedder.calls == []
    [row] = rows(session_factory)
    assert row.id == result.extraction_id
    assert row.status == "succeeded"
    assert row.report_id == report_id
    assert row.source_extraction_id is None
    assert row.model == RECORDED_MODEL
    assert row.prompt_version == PROMPT
    assert row.latency_ms == RECORDED_LATENCY_MS
    assert row.gemini_calls == 0
    assert row.severity == "medium"
    assert row.raw_output == {**VALID_OUTPUT, "severity": "medium"}
    assert row.embedding_model == EMBEDDING_MODEL
    assert row.embedding is not None
    assert list(row.embedding) == pytest.approx(deterministic_vector(HASH), abs=1e-6)
    assert replay.count(IncidentReport, IncidentReport.report_id == report_id) == 1


def test_a_second_report_with_the_same_hash_copies_the_database_row(
    replay: Harness, session_factory: sessionmaker[Session]
) -> None:
    first = replay.add_report(text=TEXT, content_hash=HASH)
    replay.process(first)
    second = replay.add_report(text=TEXT, content_hash=HASH)

    result = replay.process(second)

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    original, copy = rows(session_factory)
    assert copy.report_id == second
    assert copy.source_extraction_id == original.id
    assert copy.model == RECORDED_MODEL
    assert copy.gemini_calls == 0
    assert replay.model.calls == []
    assert replay.embedder.calls == []


def test_a_miss_in_both_tiers_ends_the_job_without_a_provider_call(
    replay: Harness, session_factory: sessionmaker[Session]
) -> None:
    report_id = replay.add_report(text="Something nobody recorded")

    result = replay.process(report_id, attempt=1, max_attempts=5)

    assert result.outcome is ExtractionOutcome.FAILED
    assert result.error_code is ExtractionErrorCode.REPLAY_CACHE_MISS
    assert result.ends_job
    assert replay.model.calls == []
    assert replay.embedder.calls == []
    [row] = rows(session_factory)
    assert row.error is not None
    assert row.error.startswith("REPLAY_CACHE_MISS: ")
    # The first attempt is final, so the report still reaches the dispatcher.
    assert replay.count(Incident, Incident.damage_type.is_(None)) == 1


def test_replay_cache_miss_is_job_ending() -> None:
    assert ExtractionErrorCode.REPLAY_CACHE_MISS in JOB_ENDING_ERROR_CODES


def test_a_manager_in_live_mode_ignores_a_given_replay_cache(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    cache = load_cache(write_cache(tmp_path / "cache", cache_line()))
    live = make_harness(session_factory, replay_cache=cache)
    report_id = live.add_report(text=TEXT, content_hash=HASH)

    result = live.process(report_id)

    assert result.outcome is ExtractionOutcome.SUCCEEDED
    assert len(live.model.calls) == 1
    [row] = rows(session_factory)
    assert row.model != RECORDED_MODEL


# Through the real worker: the queue, build_worker's cache loading and the handler.


def _settings(cache_dir: Path, **overrides: Any) -> Settings:
    fields: dict[str, Any] = {
        "gemini_api_key": "test-key",
        "worker_id": "worker-replay-jsonl",
        "replay_cache_dir": cache_dir,
        "replay_model": RECORDED_MODEL,
        "gemini_embedding_model": EMBEDDING_MODEL,
    }
    fields.update(overrides)
    return Settings(_env_file=None, **fields)


class WorkerRig:
    def __init__(self, session_factory: sessionmaker[Session], settings: Settings) -> None:
        self.session_factory = session_factory
        self.model = FakeVisionModel(model_name="gemini-live-fake")
        self.embedder = FakeEmbedder(model_name=EMBEDDING_MODEL)
        self.queue = PostgresQueue(session_factory, settings)
        self.worker: Worker = wiring.build_worker(
            settings,
            session_factory=session_factory,
            providers=wiring.Providers(vision=self.model, embedder=self.embedder),
            media=MemoryMediaStore(),
        )

    def submit(self, **report_fields: Any) -> uuid.UUID:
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


@pytest.fixture
def worker_rigs() -> Iterator[list[WorkerRig]]:
    made: list[WorkerRig] = []
    yield made
    for rig in made:
        rig.worker.close()


def test_the_replay_worker_serves_jsonl_hits_and_fails_misses_on_the_first_attempt(
    session_factory: sessionmaker[Session], tmp_path: Path, worker_rigs: list[WorkerRig]
) -> None:
    settings = _settings(
        write_cache(tmp_path / "cache", cache_line()), extraction_mode=ExtractionMode.REPLAY
    )
    rig = WorkerRig(session_factory, settings)
    worker_rigs.append(rig)
    hit = rig.submit(text=TEXT, content_hash=HASH)
    miss = rig.submit(text="Not recorded", content_hash=content_hash("Not recorded", None, None))

    rig.run_until_idle()

    assert rig.job(hit).status == JobStatus.DONE
    missed = rig.job(miss)
    assert missed.status == JobStatus.FAILED
    assert missed.attempts == 1
    assert missed.last_error is not None
    assert missed.last_error.startswith("REPLAY_CACHE_MISS")
    assert rig.model.calls == []
    assert rig.embedder.calls == []
    with session_factory() as session:
        placed = session.scalars(
            select(Incident.damage_type)
            .join(IncidentReport, IncidentReport.incident_id == Incident.id)
            .where(IncidentReport.report_id == miss)
        ).one()
    assert placed is None


def test_the_live_worker_never_reads_the_jsonl_cache(
    session_factory: sessionmaker[Session], tmp_path: Path, worker_rigs: list[WorkerRig]
) -> None:
    settings = _settings(write_cache(tmp_path / "cache", cache_line()))
    rig = WorkerRig(session_factory, settings)
    worker_rigs.append(rig)
    report_id = rig.submit(text=TEXT, content_hash=HASH)

    rig.run_until_idle()

    assert rig.job(report_id).status == JobStatus.DONE
    assert len(rig.model.calls) == 1
    [row] = rows(session_factory)
    assert row.model == "gemini-live-fake"


def test_replay_with_no_cache_directory_is_a_settings_error(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    settings = _settings(tmp_path / "nowhere", extraction_mode=ExtractionMode.REPLAY)

    with pytest.raises(WorkerSettingsError, match="REPLAY_CACHE_DIR"):
        wiring.build_worker(settings, session_factory=session_factory, media=MemoryMediaStore())


def test_replay_with_a_broken_cache_line_is_a_settings_error(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    directory = write_cache(tmp_path / "cache", cache_line(), cache_line(embedding=[0.1]))
    settings = _settings(directory, extraction_mode=ExtractionMode.REPLAY)

    with pytest.raises(WorkerSettingsError, match=":2"):
        wiring.build_worker(settings, session_factory=session_factory, media=MemoryMediaStore())


def test_live_mode_needs_no_cache_directory(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    settings = _settings(tmp_path / "nowhere")
    worker = wiring.build_worker(
        settings,
        session_factory=session_factory,
        providers=wiring.Providers(
            vision=FakeVisionModel(), embedder=FakeEmbedder(model_name=EMBEDDING_MODEL)
        ),
        media=MemoryMediaStore(),
    )
    worker.close()
