"""Composition root: builds the worker and everything it uses from settings.

Features 5 and 6 replace the placeholder merge and priority managers here. Week 2 swaps
`SingleModelCaller` for the `ModelRouter` (budget guard, Ollama fallback) here too.
"""

import logging
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from app.config import MediaStoreKind, Settings, WorkerSettingsError, check_worker_settings
from app.db.session import get_session_factory
from app.domain.enums import ExtractionMode
from app.domain.placement import IncidentPipeline
from app.extraction.inputs import NullTranscriptReader, ReportInputLoader
from app.extraction.model_calls import SingleModelCaller
from app.extraction.prompts import load_prompt
from app.extraction.providers.base import (
    Embedder,
    EmbeddingFailed,
    ModelReply,
    ModelRequest,
    ModelUnavailable,
    VisionModel,
)
from app.extraction.providers.gemini import GeminiEmbedder, GeminiVisionModel, make_client
from app.extraction.structured import StructuredExtractor
from app.managers.extraction_manager import ExtractionManager
from app.managers.incident_pipeline import (
    DefaultIncidentPipeline,
    NoopPriorityManager,
    StandaloneMergeManager,
)
from app.media.local import LocalMediaStore
from app.media.store import MediaStore
from app.queue.postgres import PostgresQueue
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.worker.handlers import ExtractReportHandler
from app.worker.main import Worker

logger = logging.getLogger(__name__)

_REPLAY_MESSAGE = "EXTRACTION_MODE=replay never calls a model"


class ReplayOnlyVisionModel:
    """Stands in for a model in replay mode, where a cache miss fails before any call."""

    model_name = "none"

    def generate(self, request: ModelRequest) -> ModelReply:
        raise ModelUnavailable(_REPLAY_MESSAGE, model=self.model_name)


class ReplayOnlyEmbedder:
    def __init__(self, model_name: str) -> None:
        self.model_name = model_name

    def embed(self, text: str) -> list[float]:
        raise EmbeddingFailed(_REPLAY_MESSAGE, self.model_name)


@dataclass(frozen=True, slots=True)
class Providers:
    vision: VisionModel
    embedder: Embedder


def build_providers(settings: Settings) -> Providers:
    check_worker_settings(settings)
    if settings.extraction_mode is ExtractionMode.REPLAY:
        return Providers(ReplayOnlyVisionModel(), ReplayOnlyEmbedder(settings.embedding_model))
    key = settings.gemini_api_key
    if key is None:  # check_worker_settings has already rejected this
        raise WorkerSettingsError("EXTRACTION_MODE=live needs GEMINI_API_KEY")
    client = make_client(api_key=key.get_secret_value(), timeout_s=settings.model_timeout_s)
    return Providers(
        vision=GeminiVisionModel(client.models, model=settings.gemini_model, owner=client),
        embedder=GeminiEmbedder(client.models, model=settings.gemini_embedding_model, owner=client),
    )


def build_media_store(settings: Settings) -> MediaStore:
    if settings.media_store is MediaStoreKind.SUPABASE:
        raise WorkerSettingsError(
            "MEDIA_STORE=supabase can't be read by the worker yet (intake task 24, Feature 11)"
        )
    return LocalMediaStore(
        root=settings.media_local_dir, public_base_url=settings.media_public_base_url
    )


def build_pipeline() -> IncidentPipeline:
    return DefaultIncidentPipeline(StandaloneMergeManager(), NoopPriorityManager())


def build_manager(
    settings: Settings,
    *,
    session_factory: sessionmaker[Session],
    providers: Providers,
    media: MediaStore,
) -> ExtractionManager:
    return ExtractionManager(
        session_factory=session_factory,
        settings=settings,
        prompt=load_prompt(settings.prompt_version),
        extractor=StructuredExtractor(SingleModelCaller(providers.vision)),
        embedder=providers.embedder,
        inputs=ReportInputLoader(media, NullTranscriptReader()),
        pipeline=build_pipeline(),
    )


def build_worker(
    settings: Settings,
    *,
    session_factory: sessionmaker[Session] | None = None,
    providers: Providers | None = None,
    media: MediaStore | None = None,
) -> Worker:
    session_factory = session_factory or get_session_factory()
    providers = providers or build_providers(settings)
    queue = PostgresQueue(session_factory, settings)
    manager = build_manager(
        settings,
        session_factory=session_factory,
        providers=providers,
        media=media or build_media_store(settings),
    )
    logger.info(
        "Extraction mode %s, prompt %s, model %s, embeddings %s",
        settings.extraction_mode,
        settings.prompt_version,
        providers.vision.model_name,
        providers.embedder.model_name,
    )
    handler = ExtractReportHandler(manager, queue, worker_id=settings.worker_id)
    return Worker(queue, {EXTRACT_REPORT_TOPIC: handler}, settings)
