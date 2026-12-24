"""The eval harness (composition root): the real intake API and worker, in process.

Reports enter only through `POST /api/v1/reports` on a `TestClient` (no socket), with the
simulator token, and are extracted and placed by `build_worker`'s worker, one report at a
time: after each submission the harness runs the worker until no job is pending or running,
so the result never depends on thread timing. The final state is read through
`EvalRepository`. The harness never writes a report or an extraction itself.

`EvalHarness.for_replay` is what `evals run` and `evals tune` use: replay mode, no API key,
one worker thread. `evals record` builds its own live settings and drives the same client.
"""

import logging
import secrets
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Final, Self

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_media_store, get_rate_limiter
from app.config import MediaStoreKind, Settings, get_settings
from app.db.session import get_session, get_session_factory
from app.domain.enums import ExtractionMode, JobStatus, LocationSource, SourceType
from app.domain.geo import LonLat
from app.evals.dataset import PHOTOS_DIR, DatasetReport
from app.evals.validate import CacheLookup, report_content_hash
from app.main import API_PREFIX, create_app
from app.managers.intake_manager import INTAKE_BUCKET
from app.media.local import LocalMediaStore
from app.priority.ranking import RankKey, rank
from app.queue.postgres import PostgresQueue
from app.rate_limit import RateLimiter
from app.repositories import merge_repository
from app.repositories.eval_repository import EvalRepository, ReportState
from app.worker.main import Worker
from app.worker.wiring import Providers, build_providers, build_worker

REPORTS_PATH: Final = f"{API_PREFIX}/reports"
SIMULATOR_TOKEN_HEADER: Final = "X-Simulator-Token"
# Every run's simulated clock starts here; a report arrives at base + offset + its index in
# milliseconds, so every `received_at` is unique and rank ties never reach the random UUID.
RECEIVED_BASE: Final = datetime(2026, 1, 15, 8, 0, tzinfo=UTC)
EVAL_ID_PREFIX: Final = "eval"
# The merge engine's warning when the candidate search is truncated (week-2 finding).
CAP_WARNING_MARKER: Final = "MERGE_MAX_CANDIDATES"
_JPEG: Final = "image/jpeg"

Sleeper = Callable[[float], None]


class HarnessError(RuntimeError):
    """The pipeline didn't behave as an eval run needs (a rejected submission, a stuck job)."""


def canonical_order(items: Sequence[DatasetReport]) -> list[DatasetReport]:
    """The fixed submission order: by offset, then `eval_id`."""
    return sorted(items, key=lambda item: (item.submitted_offset_s, item.eval_id))


def received_at(item: DatasetReport, index: int) -> datetime:
    """The simulated arrival of the item at position `index` of the canonical order."""
    return RECEIVED_BASE + timedelta(seconds=item.submitted_offset_s, milliseconds=index)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def form_fields(
    item: DatasetReport, *, client_submission_id: str, received: datetime, source: SourceType
) -> dict[str, str]:
    """The multipart fields a resident's phone would send, plus the simulator's two."""
    fields = {
        "client_submission_id": client_submission_id,
        "submitted_at": _iso(received),
        "simulated_received_at": _iso(received),
        "source": source.value,
        "location_source": LocationSource.NONE.value,
    }
    if item.text is not None:
        fields["text"] = item.text
    lat, lon = item.lat, item.lon
    match item.location_source:
        case LocationSource.GPS | LocationSource.MANUAL if lat is not None and lon is not None:
            fields |= {
                "location_source": item.location_source.value,
                "latitude": repr(lat),
                "longitude": repr(lon),
            }
            if item.accuracy_m is not None:
                fields["accuracy_m"] = repr(item.accuracy_m)
        case LocationSource.EXIF if lat is not None and lon is not None:
            # The committed photos carry no EXIF (it would publish where they were taken), so
            # the EXIF facts travel as form fields, taken when the report arrives.
            fields |= {
                "exif_latitude": repr(lat),
                "exif_longitude": repr(lon),
                "exif_taken_at": _iso(received),
            }
        case _:
            # `landmark` has no geocoder yet (Feature 13 is cut), so it is sent unlocated.
            pass
    return fields


@dataclass(frozen=True, slots=True)
class Receipt:
    report_id: uuid.UUID
    created: bool


@dataclass(frozen=True, slots=True)
class CacheMiss:
    eval_id: str
    content_hash: str


def precheck(
    dataset_dir: Path,
    items: Sequence[DatasetReport],
    cache: CacheLookup,
    recorded_failures: frozenset[str],
) -> list[CacheMiss]:
    """Items whose content has neither a recorded answer nor a recorded failure. A run with
    any of these must stop before submitting anything."""
    misses = []
    for item in canonical_order(items):
        digest = report_content_hash(dataset_dir, item)
        if cache.lookup(digest) is None and digest not in recorded_failures:
            misses.append(CacheMiss(item.eval_id, digest))
    return misses


@dataclass(frozen=True, slots=True)
class EvalReportResult:
    item: DatasetReport
    state: ReportState


@dataclass(frozen=True, slots=True)
class FailureSplit:
    recorded: int  # the content has a recorded model failure
    unexpected: int  # anything else; must be 0


@dataclass(frozen=True)
class FinalState:
    run_id: str
    reports: list[EvalReportResult]  # in canonical order
    rank_keys: list[RankKey]  # every open incident
    report_counts: dict[uuid.UUID, int]  # active reports per open incident
    failed_attempts: dict[uuid.UUID, int]  # DEFERRED rows left out
    job_counts: dict[JobStatus, int]
    cap_hits: int
    _by_eval_id: dict[str, EvalReportResult] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_by_eval_id", {r.item.eval_id: r for r in self.reports})

    def by_eval_id(self, eval_id: str) -> EvalReportResult:
        return self._by_eval_id[eval_id]

    def ranked(self) -> list[uuid.UUID]:
        return rank(self.rank_keys)

    def failure_split(self, recorded_failures: frozenset[str]) -> FailureSplit:
        missing = [r for r in self.reports if r.state.extraction is None]
        recorded = sum(1 for r in missing if r.state.content_hash in recorded_failures)
        return FailureSplit(recorded=recorded, unexpected=len(missing) - recorded)


class _CapCounter(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.hits = 0

    def emit(self, record: logging.LogRecord) -> None:
        if CAP_WARNING_MARKER in record.getMessage():
            self.hits += 1


def replay_settings(base: Settings, *, media_dir: Path) -> Settings:
    """Replay mode, a fresh simulator token, one worker thread, local media, and no key."""
    return base.model_copy(
        update={
            "extraction_mode": ExtractionMode.REPLAY,
            "gemini_api_key": None,
            "simulator_token": SecretStr(secrets.token_urlsafe(32)),
            "intake_passcode": None,
            "worker_concurrency": 1,
            "media_store": MediaStoreKind.LOCAL,
            "media_local_dir": media_dir,
        }
    )


class EvalHarness:
    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        *,
        dataset_dir: Path,
        providers: Providers | None = None,
        sleeper: Sleeper = time.sleep,
    ) -> None:
        token = settings.simulator_token
        if token is None:
            raise HarnessError("The harness needs SIMULATOR_TOKEN set in its settings")
        self.settings = settings
        self._token = token.get_secret_value()
        self._session_factory = session_factory
        self._dataset_dir = dataset_dir
        self._sleeper = sleeper
        self._queue = PostgresQueue(session_factory, settings)
        self.worker: Worker = build_worker(
            settings,
            session_factory=session_factory,
            providers=providers or build_providers(settings),
        )
        self._client = TestClient(self._build_app())
        self._cap_counter = _CapCounter()
        merge_repository.logger.addHandler(self._cap_counter)

    @classmethod
    def for_replay(
        cls,
        base: Settings,
        session_factory: sessionmaker[Session],
        *,
        dataset_dir: Path,
        media_dir: Path,
    ) -> Self:
        return cls(
            replay_settings(base, media_dir=media_dir), session_factory, dataset_dir=dataset_dir
        )

    def _build_app(self) -> FastAPI:
        settings, session_factory = self.settings, self._session_factory
        app = create_app(settings)
        limiter = RateLimiter({INTAKE_BUCKET: settings.intake_rate_limit_per_min})
        media = LocalMediaStore(
            root=settings.media_local_dir, public_base_url=settings.media_public_base_url
        )

        def session() -> Iterator[Session]:
            with session_factory() as opened:
                yield opened

        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_session_factory] = lambda: session_factory
        app.dependency_overrides[get_session] = session
        app.dependency_overrides[get_rate_limiter] = lambda: limiter
        app.dependency_overrides[get_media_store] = lambda: media
        return app

    def close(self) -> None:
        merge_repository.logger.removeHandler(self._cap_counter)
        self._client.close()
        self.worker.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def cap_hits(self) -> int:
        return self._cap_counter.hits

    @staticmethod
    def canonical_order(items: Sequence[DatasetReport]) -> list[DatasetReport]:
        return canonical_order(items)

    def submit(
        self,
        item: DatasetReport,
        *,
        client_submission_id: str,
        received: datetime,
        source: SourceType = SourceType.EVAL,
    ) -> Receipt:
        files = {}
        if item.photo is not None:
            data = (self._dataset_dir / PHOTOS_DIR / item.photo).read_bytes()
            files["photo"] = (item.photo, data, _JPEG)
        response = self._client.post(
            REPORTS_PATH,
            data=form_fields(
                item, client_submission_id=client_submission_id, received=received, source=source
            ),
            files=files,
            headers={SIMULATOR_TOKEN_HEADER: self._token},
        )
        if response.status_code not in (HTTPStatus.CREATED, HTTPStatus.OK):
            raise HarnessError(
                f"Intake rejected {item.eval_id} ({response.status_code}): {response.text}"
            )
        return Receipt(
            report_id=uuid.UUID(response.json()["report_id"]),
            created=response.status_code == HTTPStatus.CREATED,
        )

    def step(self) -> int:
        """Start every job the worker can claim now and wait for them. Returns how many."""
        started = self.worker.run_once()
        if not self.worker.drain(timeout_s=self.settings.queue_lease_s):
            raise HarnessError(f"A job ran longer than its {self.settings.queue_lease_s}s lease")
        return started

    def settle(self) -> None:
        """Run the worker until no job is pending or running. A job waiting on a retry
        backoff is waited for, up to the longest the retries could take."""
        settings = self.settings
        limit_s = (
            settings.queue_lease_s + settings.queue_max_attempts * settings.queue_backoff_max_s
        )
        deadline = time.monotonic() + limit_s
        while True:
            started = self.step()
            stats = self._queue.stats()
            if stats[JobStatus.PENDING] + stats[JobStatus.PROCESSING] == 0:
                return
            if started == 0:
                if time.monotonic() > deadline:
                    raise HarnessError(f"Jobs still waiting after {limit_s:.0f}s: {stats}")
                self._sleeper(settings.queue_poll_interval_s)

    def run(
        self, items: Sequence[DatasetReport], order: Sequence[DatasetReport] | None = None
    ) -> FinalState:
        """Submit every item (in `order`, default the canonical order), settling after each.
        Each item keeps its canonical `received_at` whatever order it is sent in."""
        canonical = canonical_order(items)
        index = {item.eval_id: position for position, item in enumerate(canonical)}
        run_id = uuid.uuid4().hex[:8]
        prefix = f"{EVAL_ID_PREFIX}:{run_id}:"
        hits_before = self.cap_hits
        for item in order if order is not None else canonical:
            self.submit(
                item,
                client_submission_id=f"{prefix}{item.eval_id}",
                received=received_at(item, index[item.eval_id]),
            )
            self.settle()
        return self._collect(run_id, prefix, canonical, self.cap_hits - hits_before)

    def _collect(
        self, run_id: str, prefix: str, canonical: list[DatasetReport], cap_hits: int
    ) -> FinalState:
        with self._session_factory() as session:
            repo = EvalRepository(session)
            states = {
                s.client_submission_id.removeprefix(prefix): s
                for s in repo.report_states(SourceType.EVAL, prefix)
            }
            rank_keys = repo.open_rank_keys()
            counts = repo.report_counts([key.incident_id for key in rank_keys])
            failed = repo.failed_attempts(SourceType.EVAL, prefix)
            jobs = repo.job_counts(prefix)
        missing = [item.eval_id for item in canonical if item.eval_id not in states]
        if missing:
            raise HarnessError(f"Submitted reports not found after the run: {missing}")
        return FinalState(
            run_id=run_id,
            reports=[EvalReportResult(item, states[item.eval_id]) for item in canonical],
            rank_keys=rank_keys,
            report_counts=counts,
            failed_attempts=failed,
            job_counts=jobs,
            cap_hits=cap_hits,
        )

    def centroid_distances(
        self, true_points: Mapping[uuid.UUID, LonLat]
    ) -> dict[uuid.UUID, float | None]:
        with self._session_factory() as session:
            return EvalRepository(session).centroid_distances(true_points)
