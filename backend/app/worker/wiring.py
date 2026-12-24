"""Composition root: builds the worker and everything it uses from settings.

The merge manager (Feature 5) ranks through the rule-based priority manager (Feature 6),
whose rules file is checked here at start. Live mode routes model calls through
`ModelRouter` (the Gemini budget guard); week 3 adds Ollama to it here.
"""

import logging
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.orm import Session, sessionmaker

from app.config import MediaStoreKind, Settings, WorkerSettingsError, check_worker_settings
from app.db.session import get_session_factory
from app.domain.enums import ExtractionMode
from app.extraction.budget import RATE_WINDOW, BudgetGuard, GeminiUsage
from app.extraction.inputs import NullTranscriptReader, ReportInputLoader
from app.extraction.model_calls import (
    EmbeddingCaller,
    ModelCaller,
    SingleEmbeddingCaller,
    SingleModelCaller,
)
from app.extraction.model_router import GuardedEmbedder, ModelRouter, UsageReader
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
from app.extraction.replay_cache import ReplayCache, ReplayCacheError
from app.extraction.structured import StructuredExtractor
from app.managers.extraction_manager import ExtractionManager
from app.managers.incident_pipeline import DefaultIncidentPipeline
from app.managers.merge_manager import SpatialMergeManager
from app.managers.placement_protocols import IncidentPipeline
from app.managers.priority_manager import DefaultPriorityManager
from app.media.local import LocalMediaStore
from app.media.store import MediaStore
from app.priority.rules import PriorityRulesError, load_rules
from app.queue.postgres import PostgresQueue
from app.queue.topics import EXTRACT_REPORT_TOPIC
from app.repositories.gemini_usage_repository import GeminiUsageRepository
from app.worker.handlers import ExtractReportHandler
from app.worker.lease import heartbeat_interval_s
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


def build_priority_manager(settings: Settings) -> DefaultPriorityManager:
    """An invalid rules file stops the worker at start (exit 2), naming the field."""
    try:
        rules = load_rules(settings.priority_rules_path)
    except PriorityRulesError as err:
        raise WorkerSettingsError(f"Invalid priority rules: {err}") from err
    return DefaultPriorityManager(rules, settings.extraction_min_confidence)


def build_pipeline(settings: Settings) -> IncidentPipeline:
    return DefaultIncidentPipeline(SpatialMergeManager(settings, build_priority_manager(settings)))


def _gemini_usage_reader(session_factory: sessionmaker[Session]) -> UsageReader:
    def gemini_usage() -> GeminiUsage:
        with session_factory() as session:
            return GeminiUsageRepository(session).usage(RATE_WINDOW)

    return gemini_usage


def _budget_guard(settings: Settings) -> BudgetGuard:
    return BudgetGuard(daily_budget=settings.gemini_daily_request_budget, rpm=settings.gemini_rpm)


def build_model_caller(
    settings: Settings, *, session_factory: sessionmaker[Session], vision: VisionModel
) -> ModelCaller:
    if settings.extraction_mode is ExtractionMode.REPLAY:
        return SingleModelCaller(vision)
    return ModelRouter(
        gemini=vision, guard=_budget_guard(settings), usage=_gemini_usage_reader(session_factory)
    )


def build_embedding_caller(
    settings: Settings, *, session_factory: sessionmaker[Session], embedder: Embedder
) -> EmbeddingCaller:
    """Embeddings pass the same budget guard as generation and count against it."""
    if settings.extraction_mode is ExtractionMode.REPLAY:
        return SingleEmbeddingCaller(embedder)
    return GuardedEmbedder(
        gemini=embedder,
        guard=_budget_guard(settings),
        usage=_gemini_usage_reader(session_factory),
        max_retry_delay=timedelta(seconds=settings.embedding_max_retry_delay_s),
    )


def build_replay_cache(settings: Settings) -> ReplayCache | None:
    """Replay mode loads the recorded JSONL cache at start; a missing or broken one stops
    the worker (exit 2). Live mode never reads it, so `evals record` gets fresh answers."""
    if settings.extraction_mode is not ExtractionMode.REPLAY:
        return None
    try:
        cache = ReplayCache.load(
            settings.replay_cache_dir,
            prompt_version=settings.prompt_version,
            model=settings.replay_model,
            embedding_model=settings.embedding_model,
        )
    except ReplayCacheError as err:
        raise WorkerSettingsError(f"Replay cache: {err}") from err
    logger.info(
        "Replay cache: %d recorded extractions from %s (model %s)",
        len(cache),
        settings.replay_cache_dir,
        settings.replay_model,
    )
    return cache


def build_manager(
    settings: Settings,
    *,
    session_factory: sessionmaker[Session],
    providers: Providers,
    media: MediaStore,
) -> ExtractionManager:
    pipeline = build_pipeline(settings)
    return ExtractionManager(
        session_factory=session_factory,
        settings=settings,
        prompt=load_prompt(settings.prompt_version),
        extractor=StructuredExtractor(
            build_model_caller(settings, session_factory=session_factory, vision=providers.vision)
        ),
        embedder=build_embedding_caller(
            settings, session_factory=session_factory, embedder=providers.embedder
        ),
        inputs=ReportInputLoader(media, NullTranscriptReader()),
        pipeline=pipeline,
        replay_cache=build_replay_cache(settings),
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
    handler = ExtractReportHandler(
        manager,
        queue,
        worker_id=settings.worker_id,
        heartbeat_interval_s=heartbeat_interval_s(settings.queue_lease_s),
    )
    return Worker(queue, {EXTRACT_REPORT_TOPIC: handler}, settings)
