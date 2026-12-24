"""`evals record` (composition root): fill the replay cache with live answers, resumably.

The only code path that calls a model, and only when the user runs it. It records through
the real pipeline: the in-process intake, then `build_worker`'s live worker with its budget
guard, repairs and `gemini_calls` accounting, in the persistent `triage_record_eval`
database. That database's `report_extractions` are the budget's ledger across a day, and its
pending jobs are how a paused recording resumes: a repeat `client_submission_id` returns
the existing report.

For each item, in offset order:
- skipped when its content hash already has a cache line (or a recorded failure, unless
  `retry_failures`);
- submitted as `rec:<prompt_version>:<eval_id>:<hash[:12]>` (`:r2`, `:r3`… for a new
  attempt after a failure), then the worker runs until its job settles;
- done → one `CacheLine` appended to `extractions-<model>-<prompt_version>.jsonl`;
  failed → one `FailureLine` appended to `failures-<model>-<prompt_version>.jsonl`. Both
  files are flushed and fsynced after every line (and their folder when a file is first
  created), so a crash loses at most that line.

A crash or Ctrl-C mid-write can leave a torn last line. Before reading either file, the
recorder cuts an incomplete last line, warns naming the file and the bytes dropped, and goes
on: that report's job is already settled in the database, so its line is written again with
no new model call. A failed job with no failures line (a crash between the two) is recorded
the same way, from the job's own error, under the same attempt, with no new call; with
`retry_failures` it is retried as a new attempt instead, which does call the model. Replay
never repairs a file.

Run one recorder at a time: two recorders on the same files aren't supported, and one could
cut a line the other is still writing.

It stops early, keeping every line so far, on the daily budget (exit 3: run it again after
the reset), on `max_calls` (exit 3), and on a rejected API key (exit 2: fix the key and run
it again; that item is resubmitted as a new attempt). `max_calls` is a soft limit: it is
checked before each item, and one item's own repair calls can take the run past it.
"""

import os
import re
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Final, TextIO

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, WorkerSettingsError, check_worker_settings
from app.db.maintenance import (
    EVAL_DATABASE_SUFFIX,
    UnsafeEvalDatabaseError,
    check_eval_database_url,
    create_database,
    migrate_head,
)
from app.db.session import make_engine, make_session_factory
from app.domain.enums import ExtractionErrorCode, ExtractionMode, ExtractionPauseReason, JobStatus
from app.evals.dataset import PHOTOS_DIR, REPORTS_FILE, DatasetError, DatasetReport, Split
from app.evals.dataset import load_reports as load_dataset_reports
from app.evals.exit_codes import ExitCode
from app.evals.harness import EvalHarness, canonical_order, received_at, replay_settings
from app.evals.validate import report_content_hash
from app.extraction.budget import RATE_WINDOW
from app.extraction.replay_cache import (
    CacheLine,
    ReplayCache,
    ReplayCacheError,
    UnsafeModelName,
    cache_file_name,
    check_model_name,
    check_prompt_version,
)
from app.repositories.eval_repository import EvalRepository, JobState, Submission
from app.repositories.extraction_pause_repository import ExtractionPauseRepository
from app.repositories.gemini_usage_repository import GeminiUsageRepository
from app.worker.wiring import Providers

FAILURES_FILE_PREFIX: Final = "failures-"
FAILURES_FILE_SUFFIX: Final = ".jsonl"
RECORD_ID_PREFIX: Final = "rec"
HASH_PREFIX_LENGTH: Final = 12
# Where the recorder's intake stores photos for its worker. Persistent like the database,
# because a job paused yesterday reads its photo today. Under the gitignored evals/runs/.
RECORD_MEDIA_DIR: Final = Path("runs") / "record-media"
_ATTEMPT_SUFFIX = re.compile(r":r(\d+)$")

Say = Callable[[str], None]
Sleeper = Callable[[float], None]
ContentHash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
NonEmpty = Annotated[str, StringConstraints(min_length=1)]


class RecordError(RuntimeError):
    """The recording can't go on (a setting, or the pipeline behaving unexpectedly)."""


class FailuresFileError(ValueError):
    """A failures file line that can't be read. The message names `file:line`."""


class FailureLine(BaseModel):
    """One permanent model failure for a content hash. Replay turns it into a
    `REPLAY_CACHE_MISS`, which places the report unclassified, as a live failure would."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    content_hash: ContentHash
    eval_id: NonEmpty
    model: NonEmpty
    prompt_version: NonEmpty
    error_code: NonEmpty
    recorded_at: AwareDatetime


def failures_file_name(model: str, prompt_version: str) -> str:
    return (
        f"{FAILURES_FILE_PREFIX}{check_model_name(model)}-"
        f"{check_prompt_version(prompt_version)}{FAILURES_FILE_SUFFIX}"
    )


def read_failures(directory: Path, *, model: str, prompt_version: str) -> frozenset[str]:
    """The content hashes with a recorded failure for this model and prompt version; empty
    when there is no file. This is the set `validate(..., recorded_failures=)` takes."""
    path = directory / failures_file_name(model, prompt_version)
    if not path.is_file():
        return frozenset()
    hashes: set[str] = set()
    with path.open(encoding="utf-8") as handle:
        for number, raw in enumerate(handle, start=1):
            if not raw.strip():
                continue
            try:
                line = FailureLine.model_validate_json(raw)
            except PydanticValidationError as err:
                problems = "; ".join(
                    f"{'.'.join(str(p) for p in e['loc']) or 'line'}: {e['msg']}"
                    for e in err.errors(include_url=False)[:3]
                )
                raise FailuresFileError(f"{path.name}:{number}: {problems}") from None
            if line.model == model and line.prompt_version == prompt_version:
                hashes.add(line.content_hash)
    return frozenset(hashes)


def _fsync_directory(directory: Path) -> None:
    """Make a new file's directory entry durable, not only its bytes."""
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _append(path: Path, line: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    created = not path.exists()
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line.model_dump_json() + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    if created:
        _fsync_directory(path.parent)


def repair_torn_tail(path: Path) -> int:
    """Cut an incomplete last line (one with no newline, left by a write that was killed)
    and return how many bytes were dropped: 0 when the file is whole or missing. A symlink is
    left alone, so the repair can only ever cut the recorder's own file."""
    if path.is_symlink() or not path.is_file():
        return 0
    with path.open("r+b") as handle:
        data = handle.read()
        if not data or data.endswith(b"\n"):
            return 0
        keep = data.rfind(b"\n") + 1
        handle.truncate(keep)
        handle.flush()
        os.fsync(handle.fileno())
    return len(data) - keep


@dataclass(frozen=True, slots=True)
class RecordOptions:
    split: Split | None = None  # None records every split
    # This run's Gemini calls, checked before each item: a soft limit, because one item's
    # repair calls can go past it.
    max_calls: int | None = None
    retry_failures: bool = False


class RecordStop(StrEnum):
    FINISHED = "finished"
    DAILY_BUDGET = "daily_budget"
    MAX_CALLS = "max_calls"
    AUTH_REJECTED = "auth_rejected"


_EXIT_CODES: Final = {
    RecordStop.FINISHED: ExitCode.OK,
    RecordStop.DAILY_BUDGET: ExitCode.PAUSED,
    RecordStop.MAX_CALLS: ExitCode.PAUSED,
    RecordStop.AUTH_REJECTED: ExitCode.USAGE,
}


@dataclass(frozen=True, slots=True)
class RecordSummary:
    recorded: int
    failed: int
    skipped: int
    remaining: int
    calls: int  # Gemini calls this run made
    stop: RecordStop
    resumes_at: datetime | None = None

    @property
    def exit_code(self) -> ExitCode:
        return _EXIT_CODES[self.stop]


def record_settings(base: Settings, *, media_dir: Path) -> Settings:
    """The replay harness's isolation (one worker thread, its own token and media folder),
    but live: recording is the one place a model is called."""
    return replay_settings(base, media_dir=media_dir).model_copy(
        update={"extraction_mode": ExtractionMode.LIVE, "gemini_api_key": base.gemini_api_key}
    )


class _Done:
    pass


@dataclass(frozen=True, slots=True)
class _Failed:
    error_code: str


@dataclass(frozen=True, slots=True)
class _Paused:
    resumes_at: datetime


_Settled = _Done | _Failed | _Paused


def _error_code(last_error: str | None) -> str:
    return (last_error or "").partition(":")[0].strip() or "UNKNOWN"


def _attempt(client_submission_id: str) -> int:
    found = _ATTEMPT_SUFFIX.search(client_submission_id)
    return int(found.group(1)) if found else 1


class Recorder:
    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        *,
        dataset_dir: Path,
        providers: Providers | None = None,
        sleeper: Sleeper = time.sleep,
        say: Say = print,
    ) -> None:
        if settings.extraction_mode is not ExtractionMode.LIVE:
            raise RecordError("Recording needs live settings; build them with record_settings")
        if settings.replay_model != settings.gemini_model:
            raise RecordError(
                f"REPLAY_MODEL ({settings.replay_model}) differs from GEMINI_MODEL "
                f"({settings.gemini_model}). Recording writes GEMINI_MODEL's answers, which "
                "replay would then ignore. Leave REPLAY_MODEL empty while recording."
            )
        self._settings = settings
        self._session_factory = session_factory
        self._dataset_dir = dataset_dir
        self._sleeper = sleeper
        self._say = say
        cache_dir = settings.replay_cache_dir
        try:
            self._cache_path = cache_dir / cache_file_name(
                settings.replay_model, settings.prompt_version
            )
            self._failures_path = cache_dir / failures_file_name(
                settings.replay_model, settings.prompt_version
            )
        except UnsafeModelName as err:
            raise RecordError(str(err)) from err
        self._harness = EvalHarness(
            settings, session_factory, dataset_dir=dataset_dir, providers=providers, sleeper=sleeper
        )

    def close(self) -> None:
        self._harness.close()

    def _load_cache(self) -> ReplayCache:
        settings = self._settings
        settings.replay_cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            cache = ReplayCache.load(
                settings.replay_cache_dir,
                prompt_version=settings.prompt_version,
                model=settings.replay_model,
                embedding_model=settings.embedding_model,
            )
        except ReplayCacheError as err:
            raise RecordError(f"The cache can't be read: {err}") from err
        return cache

    def record(self, items: Sequence[DatasetReport], options: RecordOptions) -> RecordSummary:
        settings = self._settings
        chosen = [i for i in canonical_order(items) if options.split in (None, i.split)]
        index = {item.eval_id: n for n, item in enumerate(canonical_order(items))}
        self._repair(self._cache_path)
        self._repair(self._failures_path)
        cache = self._load_cache()
        recorded_hashes: set[str] = set()  # lines this run appended
        failed_hashes = set(
            read_failures(
                settings.replay_cache_dir,
                model=settings.replay_model,
                prompt_version=settings.prompt_version,
            )
        )
        self._say(
            f"Recording {len(chosen)} reports with {settings.gemini_model} (prompt "
            f"{settings.prompt_version}) into {self._cache_path}. The budget guard counts only "
            "this database's calls: don't run the live worker today, or pass --max-calls."
        )
        with self._session_factory() as session:
            started_at = EvalRepository(session).now()
        touched: list[uuid.UUID] = []
        recorded = failed = skipped = 0

        def summary(
            stop: RecordStop, done: int, resumes_at: datetime | None = None
        ) -> RecordSummary:
            result = RecordSummary(
                recorded=recorded,
                failed=failed,
                skipped=skipped,
                remaining=len(chosen) - done,
                calls=self._calls_since(started_at, touched),
                stop=stop,
                resumes_at=resumes_at,
            )
            self._say(
                f"{result.recorded} recorded, {result.failed} failed, {result.skipped} skipped, "
                f"{result.remaining} remaining ({result.calls} Gemini calls this run)."
            )
            return result

        for done, item in enumerate(chosen):
            digest = report_content_hash(self._dataset_dir, item)
            if (
                digest in recorded_hashes
                or cache.lookup(digest) is not None
                or (digest in failed_hashes and not options.retry_failures)
            ):
                skipped += 1
                continue
            calls = self._calls_since(started_at, touched)
            if options.max_calls is not None and calls >= options.max_calls:
                self._say(f"Stopped at --max-calls {options.max_calls} ({calls} calls this run).")
                return summary(RecordStop.MAX_CALLS, done)
            retry = options.retry_failures or digest in failed_hashes
            report_id = self._submit(item, digest, received_at(item, index[item.eval_id]), retry)
            touched.append(report_id)
            settled = self._settle(report_id)
            if isinstance(settled, _Paused):
                self._say_paused(recorded, len(chosen) - done, settled.resumes_at)
                return summary(RecordStop.DAILY_BUDGET, done, settled.resumes_at)
            if isinstance(settled, _Failed):
                if settled.error_code == ExtractionErrorCode.MODEL_AUTH_REJECTED:
                    self._say(
                        f"The model provider rejected the API key while recording "
                        f"{item.eval_id}. Fix GEMINI_API_KEY in .env and run record again; "
                        "this report is resubmitted then."
                    )
                    return summary(RecordStop.AUTH_REJECTED, done)
                self._write_failure(item, digest, settled.error_code)
                failed_hashes.add(digest)
                failed += 1
                continue
            self._write_line(report_id, digest)
            recorded_hashes.add(digest)
            recorded += 1
        return summary(RecordStop.FINISHED, len(chosen))

    def _repair(self, path: Path) -> None:
        dropped = repair_torn_tail(path)
        if dropped:
            self._say(
                f"Warning: {path} ended in an incomplete line, from a recording that was cut "
                f"off. Dropped its last {dropped} bytes; that report is recorded again."
            )

    def _calls_since(self, started_at: datetime, report_ids: list[uuid.UUID]) -> int:
        with self._session_factory() as session:
            return EvalRepository(session).gemini_calls_since(started_at, report_ids)

    def _submit(
        self, item: DatasetReport, digest: str, received: datetime, retry: bool
    ) -> uuid.UUID:
        """Finds the item's latest attempt, or makes a new one. A failed attempt is retried
        under the next `:rN` only when asked, or when the key was what failed."""
        base_id = (
            f"{RECORD_ID_PREFIX}:{self._settings.prompt_version}:{item.eval_id}:"
            f"{digest[:HASH_PREFIX_LENGTH]}"
        )
        latest = self._latest_attempt(base_id)
        client_submission_id = base_id
        if latest is not None:
            client_submission_id = latest.client_submission_id
            job = latest.job
            if job is not None and job.status is JobStatus.FAILED:
                key_failed = _error_code(job.last_error) == ExtractionErrorCode.MODEL_AUTH_REJECTED
                if retry or key_failed:
                    client_submission_id = f"{base_id}:r{_attempt(latest.client_submission_id) + 1}"
        receipt = self._harness.submit(
            item, client_submission_id=client_submission_id, received=received
        )
        return receipt.report_id

    def _latest_attempt(self, base_id: str) -> Submission | None:
        with self._session_factory() as session:
            submissions = EvalRepository(session).submissions(base_id)
        attempts = [
            s
            for s in submissions
            if s.client_submission_id == base_id
            or _ATTEMPT_SUFFIX.fullmatch(s.client_submission_id.removeprefix(base_id))
        ]
        return max(attempts, key=lambda s: _attempt(s.client_submission_id), default=None)

    def _read_job(
        self, report_id: uuid.UUID
    ) -> tuple[JobState, datetime, ExtractionPauseReason | None]:
        with self._session_factory() as session:
            repo = EvalRepository(session)
            job = repo.job_state(report_id)
            now = repo.now()
            pause = ExtractionPauseRepository(session).current()
        if job is None:
            raise RecordError(f"Report {report_id} has no extraction job")
        return job, now, pause.reason if pause.paused else None

    def _settle(self, report_id: uuid.UUID) -> _Settled:
        """Run the worker until this report's job is done or failed, waiting out retry
        backoffs and rate limits. A daily-budget pause returns instead of waiting."""
        settings = self._settings
        while True:
            started = self._harness.step()
            job, now, pause = self._read_job(report_id)
            if job.status is JobStatus.DONE:
                return _Done()
            if job.status is JobStatus.FAILED:
                return _Failed(_error_code(job.last_error))
            wait_s = (job.run_at - now).total_seconds()
            if job.status is JobStatus.PENDING and wait_s > 0:
                if pause is ExtractionPauseReason.DAILY_BUDGET:
                    return _Paused(job.run_at)
                wait_s = min(wait_s, settings.eval_record_max_wait_s)
                why = "the Gemini rate limit" if pause else "the retry backoff"
                self._say(f"Waiting {wait_s:.0f}s for {why}.")
                self._sleeper(wait_s)
            elif started == 0:
                # Due but not claimed yet (or still held): poll as the worker would.
                self._sleeper(settings.queue_poll_interval_s)

    def _say_paused(self, recorded: int, left: int, resumes_at: datetime) -> None:
        with self._session_factory() as session:
            usage = GeminiUsageRepository(session).usage(RATE_WINDOW)
        self._say(
            f"Paused by the daily budget ({usage.calls_today} of "
            f"{self._settings.gemini_daily_request_budget} calls used today): {recorded} "
            f"recorded this run, {left} left; run again after {resumes_at.isoformat()}."
        )

    def _write_line(self, report_id: uuid.UUID, digest: str) -> None:
        settings = self._settings
        with self._session_factory() as session:
            repo = EvalRepository(session)
            row = repo.recorded_extraction(
                report_id, settings.prompt_version, settings.embedding_model
            )
            now = repo.now()
        if row is None:
            raise RecordError(
                f"Report {report_id}'s job is done but it has no succeeded extraction"
            )
        if row.model != settings.replay_model:
            raise RecordError(
                f"Report {report_id} was answered by {row.model}, not {settings.replay_model}; "
                "its line would never be replayed."
            )
        _append(
            self._cache_path,
            CacheLine.model_validate(
                {
                    "content_hash": digest,
                    "model": row.model,
                    "prompt_version": settings.prompt_version,
                    "output": row.output,
                    "embedding": row.embedding,
                    "embedding_model": row.embedding_model,
                    "latency_ms": row.latency_ms,
                    "recorded_at": now,
                }
            ),
        )

    def _write_failure(self, item: DatasetReport, digest: str, error_code: str) -> None:
        with self._session_factory() as session:
            now = EvalRepository(session).now()
        self._say(f"{item.eval_id} failed permanently ({error_code}); recorded as a failure.")
        _append(
            self._failures_path,
            FailureLine(
                content_hash=digest,
                eval_id=item.eval_id,
                model=self._settings.replay_model,
                prompt_version=self._settings.prompt_version,
                error_code=error_code,
                recorded_at=now,
            ),
        )


def _load_items(dataset_dir: Path) -> list[DatasetReport]:
    path = dataset_dir / REPORTS_FILE
    if not path.is_file():
        raise DatasetError(f"No {REPORTS_FILE} in {dataset_dir}; run import-sheet first.")
    items = load_dataset_reports(path)
    missing = [
        f"{i.eval_id}: {i.photo}"
        for i in items
        if i.photo is not None and not (dataset_dir / PHOTOS_DIR / i.photo).is_file()
    ]
    if missing:
        raise DatasetError("Photos missing from the dataset: " + ", ".join(missing))
    return items


def record_command(
    settings: Settings,
    options: RecordOptions,
    *,
    dataset_dir: Path,
    out: TextIO,
    err: TextIO,
    sleeper: Sleeper = time.sleep,
) -> int:
    """`evals record`: every check that needs no database runs before one is touched."""

    def complain(message: str) -> int:
        print(message, file=err)
        return ExitCode.USAGE

    url = settings.record_database_url
    try:
        check_eval_database_url(
            url,
            database_url=settings.database_url,
            test_database_url=settings.test_database_url,
            record_database_url=None,
        )
    except UnsafeEvalDatabaseError as error:
        return complain(str(error))
    live = record_settings(settings, media_dir=settings.evals_dir / RECORD_MEDIA_DIR)
    try:
        check_worker_settings(live)
        items = _load_items(dataset_dir)
    except (WorkerSettingsError, DatasetError) as error:
        return complain(str(error))
    create_database(url, allowed_suffix=EVAL_DATABASE_SUFFIX)
    migrate_head(url)
    engine = make_engine(url)
    try:
        recorder = Recorder(
            live,
            make_session_factory(engine),
            dataset_dir=dataset_dir,
            sleeper=sleeper,
            say=lambda line: print(line, file=out),
        )
        try:
            return recorder.record(items, options).exit_code
        finally:
            recorder.close()
    except RecordError as error:
        return complain(str(error))
    finally:
        engine.dispose()
