from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from http import HTTPStatus
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Cookie, Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import ApiError
from app.config import MediaStoreKind, Settings, get_settings
from app.db.extensions import REQUIRED_EXTENSIONS
from app.db.session import get_session, get_session_factory
from app.domain.auth import DispatcherSession
from app.domain.error_codes import UNSUPPORTED_MEDIA_TYPE
from app.domain.incidents import DefaultPriorityScale, PriorityScale
from app.domain.location import LocationRules
from app.extraction.providers.gemini import GeminiVisionModel, make_client
from app.managers.auth_manager import DISPATCHER_LOGIN_BUCKET, AuthManager
from app.managers.config_manager import ConfigManager
from app.managers.health_manager import HealthManager, QueueStats
from app.managers.incident_action_manager import IncidentActionManager
from app.managers.incident_detail_manager import (
    IncidentDetailManager,
    WorkOrderSummaryReader,
)
from app.managers.incident_query_manager import IncidentQueryManager
from app.managers.intake_manager import INTAKE_BUCKET, IntakeManager
from app.managers.merge_manager import SpatialMergeManager
from app.managers.priority_manager import DefaultPriorityManager
from app.managers.queue_status_manager import QueueStatusManager, RepositoryPauseReader
from app.managers.report_photo_manager import ReportPhotoManager
from app.managers.work_order_manager import WorkOrderManager
from app.media.local import LocalMediaStore
from app.media.photo import PhotoLimits, PhotoProcessor
from app.media.store import MediaStore
from app.priority.rules import PriorityRules
from app.queue.base import Queue
from app.queue.postgres import PostgresQueue
from app.rate_limit import RateLimiter
from app.repositories.incident_detail_repository import IncidentDetailRepository
from app.repositories.incident_event_repository import IncidentEventFeed
from app.repositories.incident_read_repository import IncidentReadRepository
from app.repositories.system_repository import SystemRepository
from app.repositories.work_order_repository import RepositoryWorkOrderSummaryReader
from app.security.session_token import SessionTokens
from app.stream.hub import HubSettings, StreamHub
from app.work_orders.description import DescriptionWriter, load_work_order_prompt
from app.work_orders.rules import WorkOrderRules

SessionDep = Annotated[Session, Depends(get_session)]


def get_required_extensions() -> Sequence[str]:
    return REQUIRED_EXTENSIONS


def get_queue(
    session_factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Queue:
    # PostgresQueue holds no state beyond these two references, so building it per request is free.
    return PostgresQueue(session_factory, settings)


def get_queue_stats(queue: Annotated[Queue, Depends(get_queue)]) -> QueueStats:
    return queue.stats


def get_health_manager(
    session: SessionDep,
    queue_stats: Annotated[QueueStats, Depends(get_queue_stats)],
    required_extensions: Annotated[Sequence[str], Depends(get_required_extensions)],
) -> HealthManager:
    return HealthManager(
        system_repository=SystemRepository(session),
        queue_stats=queue_stats,
        required_extensions=required_extensions,
    )


# --- Dispatcher auth (Feature 4) ---

SESSION_COOKIE_NAME = "dispatch_session"
UNAUTHENTICATED_CODE = "UNAUTHENTICATED"
UNAUTHENTICATED_MESSAGE = "Sign in to continue."


@lru_cache
def get_rate_limiter() -> RateLimiter:
    # One limiter per process for every bucket (contracts R12): the moving windows must
    # survive across requests, and intake, status polling and login share one instance.
    settings = get_settings()
    return RateLimiter(
        {
            INTAKE_BUCKET: settings.intake_rate_limit_per_min,
            DISPATCHER_LOGIN_BUCKET: settings.login_rate_limit_per_min,
        }
    )


def _utc_now() -> datetime:
    return datetime.now(UTC)


Clock = Callable[[], datetime]


def get_clock() -> Clock:
    """The wall clock, as a dependency so tests can move it (the stream's session expiry)."""
    return _utc_now


def get_auth_manager(
    settings: Annotated[Settings, Depends(get_settings)],
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> AuthManager:
    password = settings.dispatcher_password
    secret = settings.session_secret
    tokens = (
        SessionTokens(secret=secret.get_secret_value(), ttl=timedelta(hours=settings.session_ttl_h))
        if secret is not None
        else None
    )
    return AuthManager(
        password=password.get_secret_value() if password is not None else None,
        tokens=tokens,
        limiter=limiter,
        clock=_utc_now,
    )


def require_dispatcher(
    manager: Annotated[AuthManager, Depends(get_auth_manager)],
    token: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None,
) -> DispatcherSession:
    """Every dispatcher endpoint depends on this; tests/test_dispatcher_auth_guard.py checks."""
    session = manager.read(token)
    if session is None:
        raise ApiError(
            code=UNAUTHENTICATED_CODE,
            message=UNAUTHENTICATED_MESSAGE,
            status=HTTPStatus.UNAUTHORIZED,
        )
    return session


DispatcherDep = Annotated[DispatcherSession, Depends(require_dispatcher)]


JSON_MEDIA_TYPE = "application/json"
JSON_REQUIRED_MESSAGE = "Send this request as JSON."


def require_json_body(request: Request) -> None:
    """Put on every POST a dispatcher session can make (not the multipart report form).

    A cross-site page can POST with no CORS preflight only with no Content-Type or a
    text, form or multipart one, and FastAPI parses a body with no Content-Type as JSON.
    Without this check such a request reaches the route carrying the dispatcher's cookie;
    `SameSite=Lax` alone doesn't cover sibling subdomains. tests/test_incident_api_csrf.py
    walks every POST route.
    """
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != JSON_MEDIA_TYPE:
        raise ApiError(
            code=UNSUPPORTED_MEDIA_TYPE,
            message=JSON_REQUIRED_MESSAGE,
            status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
        )


JsonBodyDep = Depends(require_json_body)


# --- Incident read model (Feature 4) ---


def get_priority_scale(request: Request) -> PriorityScale:
    # The rules `create_app` loaded, so `priority_capped` uses the scoring's own cap.
    rules: PriorityRules = request.app.state.priority_rules
    return DefaultPriorityScale(score=rules.max_score)


def get_incident_query_manager(
    session: SessionDep,
    settings: Annotated[Settings, Depends(get_settings)],
    priority_scale: Annotated[PriorityScale, Depends(get_priority_scale)],
) -> IncidentQueryManager:
    return IncidentQueryManager(
        repository=IncidentReadRepository(session),
        priority_scale=priority_scale,
        map_cap=settings.map_max_incidents,
    )


# --- Live stream (Feature 4) ---


def build_stream_hub(settings: Settings, session_factory: sessionmaker[Session]) -> StreamHub:
    """One per app, built in the lifespan: every `/stream` connection shares its poller."""
    status = QueueStatusManager(
        queue_stats=PostgresQueue(session_factory, settings).stats,
        pause_reader=RepositoryPauseReader(session_factory),
    )
    return StreamHub(
        feed=IncidentEventFeed(session_factory),
        status=status.status,
        settings=HubSettings.from_settings(settings),
    )


def get_stream_hub(request: Request) -> StreamHub:
    hub: StreamHub = request.app.state.stream_hub
    return hub


# --- Report intake and public config (Feature 2) ---


def get_media_store(settings: Annotated[Settings, Depends(get_settings)]) -> MediaStore:
    if settings.media_store is MediaStoreKind.SUPABASE:
        raise NotImplementedError("MEDIA_STORE=supabase arrives with intake plan task 24 (F11)")
    # Stateless apart from two strings, so building it per request is free.
    return LocalMediaStore(
        root=settings.media_local_dir, public_base_url=settings.media_public_base_url
    )


def location_rules_from(settings: Settings) -> LocationRules:
    return LocationRules(
        bbox=settings.town_bbox,
        manual_pin_accuracy_m=settings.manual_pin_accuracy_m,
        exif_max_age=timedelta(hours=settings.exif_max_age_h),
        exif_assumed_accuracy_m=settings.exif_assumed_accuracy_m,
    )


def photo_limits_from(settings: Settings) -> PhotoLimits:
    return PhotoLimits(
        max_bytes=settings.max_photo_bytes,
        max_pixels=settings.max_photo_pixels,
        max_side_px=settings.photo_max_side_px,
        jpeg_quality=settings.photo_jpeg_quality,
        tz=ZoneInfo(settings.town_tz),
        max_concurrent_decodes=settings.photo_max_concurrent_decodes,
    )


def get_intake_manager(
    session: SessionDep,
    settings: Annotated[Settings, Depends(get_settings)],
    queue: Annotated[Queue, Depends(get_queue)],
    media: Annotated[MediaStore, Depends(get_media_store)],
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> IntakeManager:
    return IntakeManager(
        session=session,
        queue=queue,
        media=media,
        photos=PhotoProcessor(photo_limits_from(settings)),
        limiter=limiter,
        location_rules=location_rules_from(settings),
        town_name=settings.town_name,
    )


def get_config_manager(settings: Annotated[Settings, Depends(get_settings)]) -> ConfigManager:
    return ConfigManager(settings)


# --- Incident detail, actions and photos (Feature 7) ---


def get_work_order_reader(session: SessionDep) -> WorkOrderSummaryReader:
    return RepositoryWorkOrderSummaryReader(session)


def get_incident_detail_manager(
    session: SessionDep,
    settings: Annotated[Settings, Depends(get_settings)],
    priority_scale: Annotated[PriorityScale, Depends(get_priority_scale)],
    work_orders: Annotated[WorkOrderSummaryReader, Depends(get_work_order_reader)],
) -> IncidentDetailManager:
    return IncidentDetailManager(
        repository=IncidentDetailRepository(session),
        work_orders=work_orders,
        priority_scale=priority_scale,
        min_confidence=settings.extraction_min_confidence,
    )


def get_incident_action_manager(
    request: Request,
    session: SessionDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> IncidentActionManager:
    # The rules `create_app` loaded, as the worker and `recompute` use them.
    rules: PriorityRules = request.app.state.priority_rules
    priority = DefaultPriorityManager(rules, settings.extraction_min_confidence)
    return IncidentActionManager(
        session=session, merge=SpatialMergeManager(settings, priority), priority=priority
    )


def get_report_photo_manager(
    session: SessionDep, media: Annotated[MediaStore, Depends(get_media_store)]
) -> ReportPhotoManager:
    return ReportPhotoManager(session=session, media=media)


# --- Work orders (Feature 8) ---


def build_description_writer(settings: Settings) -> DescriptionWriter:
    """Built once by `create_app`. No key, a blank key or `WORK_ORDER_USE_LLM=false` means no
    model, so every description is the template. Building the client opens no connection."""
    prompt = load_work_order_prompt(settings.work_order_prompt_version)
    key = settings.gemini_api_key
    secret = "" if key is None else key.get_secret_value().strip()
    if not settings.work_order_use_llm or not secret:
        return DescriptionWriter(None, prompt)
    client = make_client(api_key=secret, timeout_s=settings.work_order_llm_timeout_s)
    model = GeminiVisionModel(client.models, model=settings.gemini_model, owner=client)
    return DescriptionWriter(model, prompt)


def get_description_writer(request: Request) -> DescriptionWriter:
    writer: DescriptionWriter = request.app.state.work_order_writer
    return writer


def get_work_order_manager(
    session: SessionDep,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    writer: Annotated[DescriptionWriter, Depends(get_description_writer)],
) -> WorkOrderManager:
    rules: WorkOrderRules = request.app.state.work_order_rules
    return WorkOrderManager(session=session, rules=rules, writer=writer, settings=settings)
