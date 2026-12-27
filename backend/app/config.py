import os
import socket
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    Field,
    PositiveFloat,
    PositiveInt,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.domain.enums import EmbeddingProvider, ExtractionMode
from app.domain.geo import BBox, LonLat

# The packaged rules file (Feature 6), resolved from this file so the working directory
# doesn't matter. Settings only point at it; each composition root loads and checks it.
DEFAULT_PRIORITY_RULES_PATH = Path(__file__).resolve().parent / "priority" / "rules.yaml"
# The packaged work order crew rules (Feature 8), loaded and checked by `create_app`.
DEFAULT_WORK_ORDER_RULES_PATH = Path(__file__).resolve().parent / "work_orders" / "rules.yaml"
# A floor, not a setting: the token skips the rate limit and sets received times.
SIMULATOR_TOKEN_MIN_LENGTH = 32


def _default_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


class MediaStoreKind(StrEnum):
    LOCAL = "local"
    SUPABASE = "supabase"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://triage:triage@localhost:5435/triage"
    test_database_url: str = "postgresql+psycopg://triage:triage@localhost:5435/triage_test"

    queue_lease_s: PositiveInt = 60
    queue_max_attempts: PositiveInt = 5
    queue_backoff_base_s: PositiveFloat = 2
    queue_backoff_max_s: PositiveFloat = 60
    queue_poll_interval_s: PositiveFloat = 1
    worker_id: str = Field(default_factory=_default_worker_id, min_length=1)
    worker_topic: str = Field(default="extract_report", min_length=1)

    # Dispatcher login (Feature 4). No defaults for the two secrets: when either is unset,
    # login is disabled rather than running with a guessable value.
    dispatcher_password: SecretStr | None = None
    session_secret: SecretStr | None = Field(default=None, min_length=32)
    session_ttl_h: PositiveInt = 12
    login_rate_limit_per_min: PositiveInt = 5
    cookie_secure: bool = False
    map_max_incidents: PositiveInt = 2000
    # Live stream (Feature 4). One poller per API process reads at most
    # `stream_batch_limit` events a tick; the lookback re-reads recent events because
    # `created_at` is a transaction's start time, so a slow commit can land behind the cursor.
    stream_poll_interval_s: PositiveFloat = 1
    stream_lookback_s: float = Field(default=5, ge=0)
    stream_batch_limit: PositiveInt = 1000
    stream_buffer_size: PositiveInt = 1000
    stream_stats_interval_s: PositiveFloat = 5
    stream_heartbeat_s: PositiveFloat = 15
    stream_retry_ms: PositiveInt = 3000
    # Open `/stream` connections per API process; past this, `/stream` answers 503.
    stream_max_subscribers: PositiveInt = 50

    # Extraction worker (Feature 3). The key is optional here so the API process can start
    # without it; check_worker_settings() enforces it when the worker starts.
    extraction_mode: ExtractionMode = ExtractionMode.LIVE
    prompt_version: str = Field(default="v1", min_length=1)
    gemini_api_key: SecretStr | None = None
    gemini_model: str = Field(default="gemini-3.5-flash-lite", min_length=1)
    gemini_embedding_model: str = Field(default="gemini-embedding-001", min_length=1)
    model_timeout_s: PositiveFloat = 30
    # Kept below the free tier's real limits, which Google changes; counted in the database.
    gemini_daily_request_budget: PositiveInt = 200
    gemini_rpm: PositiveInt = 8
    # Gemini 429s on embeddings that defer one job (refunding its attempt) before further
    # ones spend attempts, so an embedding quota that stays exhausted ends the job.
    embedding_max_deferrals: int = Field(default=3, ge=0)
    # The longest a rate-limited embedding defers its job, whatever retry delay Gemini sends.
    embedding_max_retry_delay_s: PositiveFloat = 3600
    embedding_provider: EmbeddingProvider = EmbeddingProvider.GEMINI
    worker_concurrency: PositiveInt = 2
    # D9: a succeeded extraction below this is placed as unclassified (Feature 9 tunes it).
    extraction_min_confidence: float = Field(default=0.4, ge=0, le=1)

    # Ranking rules (Feature 6). `recompute` rescores open incidents a chunk at a time.
    priority_rules_path: Path = DEFAULT_PRIORITY_RULES_PATH
    priority_recompute_chunk_size: PositiveInt = 200
    priority_recompute_max_chunks: PositiveInt = 500

    # Work orders (Feature 8). A draft calls Gemini only when this is on, a key is set,
    # extraction isn't paused and the shared budget, minus the reserve kept for reports,
    # allows it; otherwise it uses the template at once. CI and evals set it false.
    work_order_use_llm: bool = True
    work_order_llm_timeout_s: PositiveFloat = 8
    work_order_llm_reserve: int = Field(default=20, ge=0)
    work_order_prompt_version: str = Field(default="wo-v1", min_length=1)
    work_order_rules_path: Path = DEFAULT_WORK_ORDER_RULES_PATH

    # Merge engine (Feature 5; Feature 9 tunes them). Confidence uses the D9 setting above.
    merge_max_distance_m: PositiveFloat = 150
    merge_time_window_h: PositiveFloat = 12
    merge_min_similarity: float = Field(default=0.75, gt=0, le=1)
    merge_allow_incident_merge: bool = True
    merge_min_radius_m: PositiveFloat = 10
    # The candidate search keeps only this many members, nearest first.
    merge_max_candidates: PositiveInt = 200

    # Report intake (Feature 2). Town defaults are Pleasanton (contracts D1). The comma lists
    # use NoDecode, because pydantic-settings would otherwise expect JSON.
    town_name: str = Field(default="Pleasanton", min_length=1)
    town_bbox: Annotated[BBox, NoDecode] = BBox(
        min_lon=-121.95, min_lat=37.61, max_lon=-121.80, max_lat=37.71
    )
    town_center: Annotated[LonLat, NoDecode] = LonLat(lon=-121.8747, lat=37.6624)
    town_tz: str = "America/Los_Angeles"
    intake_good_accuracy_m: PositiveFloat = 100
    manual_pin_accuracy_m: PositiveFloat = 30
    exif_max_age_h: PositiveFloat = 48
    exif_assumed_accuracy_m: PositiveFloat = 50
    intake_rate_limit_per_min: PositiveInt = 10
    intake_status_rate_limit_per_min: PositiveInt = 30
    max_photo_bytes: PositiveInt = 10_485_760
    max_photo_pixels: PositiveInt = 40_000_000
    photo_max_concurrent_decodes: PositiveInt = 2
    photo_max_side_px: PositiveInt = 1600
    photo_jpeg_quality: int = Field(default=85, ge=1, le=100)
    media_store: MediaStoreKind = MediaStoreKind.LOCAL
    media_local_dir: Path = Path("./media")
    media_public_base_url: str = Field(default="/media", min_length=1)
    # How long a dispatcher's browser may keep a photo from GET /report/photo (Feature 7).
    report_photo_cache_max_age_s: PositiveInt = 3600
    supabase_url: str | None = None
    supabase_service_key: SecretStr | None = None
    supabase_bucket: str | None = None
    # Unset (or empty) means no passcode / no simulator rights.
    intake_passcode: SecretStr | None = None
    simulator_token: SecretStr | None = None
    voice_enabled: bool = False

    # Evals and the storm simulator (Feature 9). Each run gets its own `_eval` database on
    # the compose server; app.db.maintenance refuses any other name. The paths are relative
    # to backend/, where the commands run. A blank REPLAY_MODEL means GEMINI_MODEL.
    eval_database_url: str = "postgresql+psycopg://triage:triage@localhost:5435/triage_eval"
    storm_database_url: str = "postgresql+psycopg://triage:triage@localhost:5435/triage_storm_eval"
    record_database_url: str = (
        "postgresql+psycopg://triage:triage@localhost:5435/triage_record_eval"
    )
    replay_cache_dir: Path = Path("../evals/cache")
    replay_model: str = ""
    evals_dir: Path = Path("../evals")
    # `evals record` sleeps through a rate-limit wait or retry backoff in steps of at most this.
    eval_record_max_wait_s: PositiveFloat = 70
    # The storm's own api and worker subprocesses: their QUEUE_LEASE_S (short, so a killed
    # worker's jobs come back quickly), how long the api gets to answer /health, and how
    # long a child gets after SIGTERM before it is killed.
    storm_queue_lease_s: PositiveInt = 10
    storm_start_timeout_s: PositiveFloat = 60
    storm_stop_timeout_s: PositiveFloat = 15
    # After the last send the storm waits for its queue to empty, for at most
    # storm_drain_lease_multiple x storm_queue_lease_s + storm_drain_extra_s; jobs still
    # waiting then are reported as lost. The queue depth is sampled every interval.
    storm_drain_lease_multiple: PositiveInt = 3
    storm_drain_extra_s: PositiveFloat = 120
    storm_sample_interval_s: PositiveFloat = 1
    # Timeout of one intake request from the storm's submitter.
    storm_request_timeout_s: PositiveFloat = 30
    # The chaos kill waits up to this long for worker 1 to hold a job, so it lands mid-job.
    storm_chaos_wait_s: PositiveFloat = 10

    @field_validator("town_bbox", mode="before")
    @classmethod
    def _parse_town_bbox(cls, value: Any) -> Any:
        return BBox.parse(value) if isinstance(value, str) else value

    @field_validator("town_center", mode="before")
    @classmethod
    def _parse_town_center(cls, value: Any) -> Any:
        return LonLat.parse(value) if isinstance(value, str) else value

    @field_validator("town_tz")
    @classmethod
    def _known_time_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as err:
            raise ValueError(f"Unknown time zone {value!r}") from err
        return value

    @field_validator(
        "intake_passcode",
        "simulator_token",
        "supabase_service_key",
        "dispatcher_password",
        mode="before",
    )
    @classmethod
    def _blank_secret_is_unset(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("simulator_token")
    @classmethod
    def _simulator_token_is_long(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < SIMULATOR_TOKEN_MIN_LENGTH:
            raise ValueError(
                f"SIMULATOR_TOKEN must be at least {SIMULATOR_TOKEN_MIN_LENGTH} characters "
                "(a long random secret), or empty to grant no simulator rights"
            )
        return value

    @model_validator(mode="after")
    def _backoff_cap_not_below_base(self) -> Self:
        if self.queue_backoff_max_s < self.queue_backoff_base_s:
            raise ValueError(
                "queue_backoff_max_s must be greater than or equal to queue_backoff_base_s"
            )
        return self

    @model_validator(mode="after")
    def _town_center_inside_bbox(self) -> Self:
        if not self.town_bbox.contains(self.town_center):
            raise ValueError("town_center must be inside town_bbox")
        return self

    @model_validator(mode="after")
    def _replay_model_defaults_to_gemini_model(self) -> Self:
        if not self.replay_model.strip():
            self.replay_model = self.gemini_model
        return self

    @model_validator(mode="after")
    def _work_order_reserve_below_daily_budget(self) -> Self:
        if self.work_order_llm_reserve >= self.gemini_daily_request_budget:
            raise ValueError(
                f"work_order_llm_reserve ({self.work_order_llm_reserve}) must be below "
                f"gemini_daily_request_budget ({self.gemini_daily_request_budget}), or work "
                "orders could never call Gemini"
            )
        return self

    @model_validator(mode="after")
    def _supabase_store_is_configured(self) -> Self:
        if self.media_store is MediaStoreKind.SUPABASE and not (
            self.supabase_url and self.supabase_service_key and self.supabase_bucket
        ):
            raise ValueError(
                "MEDIA_STORE=supabase needs supabase_url, supabase_service_key and supabase_bucket"
            )
        return self

    @property
    def embedding_model(self) -> str:
        """The name stored in `report_extractions.embedding_model` and used in cache keys."""
        if self.embedding_provider is EmbeddingProvider.GEMINI:
            return self.gemini_embedding_model
        raise WorkerSettingsError(
            f"EMBEDDING_PROVIDER={self.embedding_provider} has no embedder yet"
        )


class WorkerSettingsError(ValueError):
    """A setting combination the extraction worker can't run with."""


def check_worker_settings(settings: Settings) -> None:
    """Fail fast at worker start, naming the setting to fix."""
    if settings.embedding_provider is not EmbeddingProvider.GEMINI:
        raise WorkerSettingsError(
            f"EMBEDDING_PROVIDER={settings.embedding_provider} is not supported yet: "
            "the Ollama adapter arrives in week 2. Use EMBEDDING_PROVIDER=gemini."
        )
    if settings.extraction_mode is ExtractionMode.REPLAY:
        return
    key = settings.gemini_api_key
    if key is None or not key.get_secret_value().strip():
        raise WorkerSettingsError(
            "EXTRACTION_MODE=live needs GEMINI_API_KEY (get a free key in Google AI Studio), "
            "or set EXTRACTION_MODE=replay to use cached extractions only."
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
