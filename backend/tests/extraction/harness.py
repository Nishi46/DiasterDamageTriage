"""Builds an ExtractionManager on the test database with fake providers."""

import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.enums import ExtractionMode
from app.extraction.inputs import NullTranscriptReader, ReportInputLoader
from app.extraction.model_calls import (
    EmbeddingCaller,
    ModelCaller,
    SingleEmbeddingCaller,
    SingleModelCaller,
)
from app.extraction.prompts import load_prompt
from app.extraction.replay_cache import ReplayCache
from app.extraction.structured import StructuredExtractor
from app.managers.extraction_manager import ExtractionManager, ExtractionResult
from app.managers.incident_pipeline import DefaultIncidentPipeline
from app.managers.placement_protocols import IncidentPipeline
from app.models.reports import Report
from tests.extraction.fakes import (
    FakeEmbedder,
    FakeVisionModel,
    MemoryMediaStore,
    StandaloneMergeManager,
    UnrankedPriority,
)
from tests.factories import make_report

PHOTOS = Path(__file__).resolve().parent.parent / "fixtures" / "photos"
GEMINI = "gemini-2.5-flash"


@dataclass
class Harness:
    manager: ExtractionManager
    model: FakeVisionModel
    embedder: FakeEmbedder
    media: MemoryMediaStore
    session_factory: sessionmaker[Session]
    lease_lost: threading.Event = field(default_factory=threading.Event)

    def process(
        self, report_id: uuid.UUID, *, attempt: int = 1, max_attempts: int = 5
    ) -> ExtractionResult:
        return self.manager.process(
            report_id, attempt=attempt, max_attempts=max_attempts, lease_lost=self.lease_lost
        )

    def add_report(self, **overrides: Any) -> uuid.UUID:
        with self.session_factory() as session:
            report = make_report(**overrides)
            session.add(report)
            session.commit()
            return report.id

    def add_photo_report(self, photo: bytes | None = None, **overrides: Any) -> uuid.UUID:
        key = f"reports/{uuid.uuid4().hex}/photo.jpg"
        self.media.put(key, photo or (PHOTOS / "tiny.jpg").read_bytes(), "image/jpeg")
        return self.add_report(photo_key=key, **overrides)

    def count(self, model: type, *where: Any) -> int:
        with self.session_factory() as session:
            return session.scalar(select(func.count()).select_from(model).where(*where)) or 0


def default_pipeline(settings: Settings | None = None) -> DefaultIncidentPipeline:
    settings = settings or Settings(_env_file=None)
    """Never merges, so extraction tests can count one incident per report."""
    return DefaultIncidentPipeline(
        StandaloneMergeManager(
            min_confidence=settings.extraction_min_confidence, priority=UnrankedPriority()
        )
    )


def make_harness(
    session_factory: sessionmaker[Session],
    *,
    model: FakeVisionModel | None = None,
    embedder: FakeEmbedder | None = None,
    mode: ExtractionMode = ExtractionMode.LIVE,
    embedding_model: str = "gemini-embedding-001",
    pipeline: IncidentPipeline | None = None,
    caller: ModelCaller | None = None,
    embedding_caller: EmbeddingCaller | None = None,
    replay_cache: ReplayCache | None = None,
) -> Harness:
    settings = Settings(
        _env_file=None,
        extraction_mode=mode,
        gemini_api_key="test-key",
        gemini_embedding_model=embedding_model,
    )
    model = model or FakeVisionModel(model_name=GEMINI)
    embedder = embedder or FakeEmbedder(model_name=embedding_model)
    media = MemoryMediaStore()
    manager = ExtractionManager(
        session_factory=session_factory,
        settings=settings,
        prompt=load_prompt(settings.prompt_version),
        extractor=StructuredExtractor(caller or SingleModelCaller(model)),
        embedder=embedding_caller or SingleEmbeddingCaller(embedder),
        inputs=ReportInputLoader(media, NullTranscriptReader()),
        pipeline=pipeline or default_pipeline(settings),
        replay_cache=replay_cache,
    )
    return Harness(manager, model, embedder, media, session_factory)


__all__ = ["GEMINI", "Harness", "Report", "make_harness"]
