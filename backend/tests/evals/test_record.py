"""`evals record`: fills the replay cache through the real live pipeline, resumably.

Fake providers only (tests never call a model). Time is moved by shifting the database's
timestamps back, which is what a real wait would amount to for the budget guard and the
queue.
"""

import io
import json
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.domain.content_hash import content_hash
from app.evals import record as record_module
from app.evals.dataset import PHOTOS_DIR, DatasetReport, Split
from app.evals.exit_codes import ExitCode
from app.evals.record import (
    FailureLine,
    FailuresFileError,
    Recorder,
    RecordOptions,
    RecordStop,
    failures_file_name,
    read_failures,
    record_command,
    record_settings,
    repair_torn_tail,
)
from app.extraction.providers.base import ModelAuthRejected
from app.extraction.replay_cache import ReplayCache, UnsafeModelName, cache_file_name
from app.models.queue_jobs import QueueJob
from app.models.reports import Report, ReportExtraction
from app.models.system_flags import SystemFlag
from app.repositories.extraction_pause_repository import EXTRACTION_PAUSE_KEY
from app.worker.wiring import Providers
from tests.evals.helpers import BuiltDataset, build_dataset
from tests.extraction.fakes import VALID_OUTPUT, FakeEmbedder, FakeVisionModel

THREE = ("r001", "r002", "r004")  # distinct content: two photos with text, one photo only


@pytest.fixture
def dataset(tmp_path: Path) -> BuiltDataset:
    built = build_dataset(tmp_path / "dataset")
    built.rewrite(reports=[r for r in built.reports if r.eval_id in THREE])
    return built


def _base(tmp_path: Path, **overrides: Any) -> Settings:
    fields: dict[str, Any] = {
        "gemini_api_key": "test-key",
        "replay_cache_dir": tmp_path / "cache",
        "evals_dir": tmp_path / "evals",
        "intake_passcode": None,
        # Some tests shrink the daily budget below the work order reserve (Feature 8).
        "work_order_llm_reserve": 0,
    }
    fields.update(overrides)
    return Settings(_env_file=None, **fields)


class Clock:
    """Moves the database's notion of "now" forward by shifting every timestamp back."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory
        self.sleeps: list[float] = []

    def advance(self, by: timedelta) -> None:
        with self._session_factory() as session:
            session.execute(
                update(ReportExtraction).values(created_at=ReportExtraction.created_at - by)
            )
            session.execute(update(QueueJob).values(run_at=QueueJob.run_at - by))
            session.execute(
                update(SystemFlag).where(SystemFlag.key == EXTRACTION_PAUSE_KEY).values(value={})
            )
            session.commit()

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.advance(timedelta(seconds=seconds + 1))

    def next_day(self) -> None:
        self.advance(timedelta(days=1))


@pytest.fixture
def clock(session_factory: sessionmaker[Session]) -> Clock:
    return Clock(session_factory)


class Rig:
    def __init__(
        self,
        tmp_path: Path,
        session_factory: sessionmaker[Session],
        dataset: BuiltDataset,
        clock: Clock,
    ) -> None:
        self.tmp_path = tmp_path
        self.session_factory = session_factory
        self.dataset = dataset
        self.clock = clock
        self.out = io.StringIO()
        self.models: list[FakeVisionModel] = []
        self.embedders: list[FakeEmbedder] = []

    def record(
        self,
        options: RecordOptions | None = None,
        *,
        model: FakeVisionModel | None = None,
        **settings: Any,
    ) -> Any:
        base = _base(self.tmp_path, **settings)
        model = model or FakeVisionModel(model_name=base.gemini_model)
        embedder = FakeEmbedder()
        self.models.append(model)
        self.embedders.append(embedder)
        recorder = Recorder(
            record_settings(base, media_dir=self.tmp_path / "media"),
            self.session_factory,
            dataset_dir=self.dataset.root,
            providers=Providers(vision=model, embedder=embedder),
            sleeper=self.clock.sleep,
            say=lambda line: print(line, file=self.out),
        )
        try:
            return recorder.record(self.dataset.reports, options or RecordOptions())
        finally:
            recorder.close()

    @property
    def settings(self) -> Settings:
        return _base(self.tmp_path)

    def cache_path(self) -> Path:
        s = self.settings
        return s.replay_cache_dir / cache_file_name(s.replay_model, s.prompt_version)

    def failures_path(self) -> Path:
        s = self.settings
        return s.replay_cache_dir / failures_file_name(s.replay_model, s.prompt_version)

    def lines(self) -> list[dict[str, Any]]:
        path = self.cache_path()
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def cache(self) -> ReplayCache:
        s = self.settings
        return ReplayCache.load(
            s.replay_cache_dir,
            prompt_version=s.prompt_version,
            model=s.replay_model,
            embedding_model=s.embedding_model,
        )

    def hash_of(self, eval_id: str) -> str:
        report = next(r for r in self.dataset.reports if r.eval_id == eval_id)
        return _expected_hash(self.dataset.root, report)

    def reports(self) -> int:
        with self.session_factory() as session:
            return session.scalar(select(func.count()).select_from(Report)) or 0

    def submission_ids(self) -> list[str]:
        with self.session_factory() as session:
            return sorted(session.scalars(select(Report.client_submission_id)))


def _expected_hash(dataset_dir: Path, report: DatasetReport) -> str:
    photo = (dataset_dir / PHOTOS_DIR / report.photo).read_bytes() if report.photo else None
    return content_hash(report.text, photo, None)


@pytest.fixture
def rig(
    tmp_path: Path, session_factory: sessionmaker[Session], dataset: BuiltDataset, clock: Clock
) -> Iterator[Rig]:
    yield Rig(tmp_path, session_factory, dataset, clock)


def test_records_one_line_per_item_that_replay_can_load(rig: Rig) -> None:
    summary = rig.record()

    assert summary.stop is RecordStop.FINISHED
    assert summary.exit_code == ExitCode.OK
    assert (summary.recorded, summary.failed, summary.remaining) == (3, 0, 0)
    lines = rig.lines()
    assert sorted(line["content_hash"] for line in lines) == sorted(map(rig.hash_of, THREE))
    cache = rig.cache()
    assert len(cache) == 3
    recorded = cache.lookup(rig.hash_of("r001"))
    assert recorded is not None
    assert recorded.output.model_dump(mode="json") == VALID_OUTPUT
    assert recorded.model == rig.settings.replay_model
    assert all(r.startswith("rec:v1:") for r in rig.submission_ids())


def test_a_second_run_submits_nothing_and_calls_nothing(rig: Rig) -> None:
    rig.record()
    reports_after_first = rig.reports()

    summary = rig.record()

    assert summary.skipped == 3
    assert summary.recorded == 0
    assert rig.reports() == reports_after_first
    assert rig.models[-1].calls == []
    assert rig.embedders[-1].calls == []
    assert len(rig.lines()) == 3


def test_daily_budget_stops_cleanly_then_resumes_next_day(rig: Rig) -> None:
    # Each item costs 2 calls (generation and embedding): the third is over a budget of 4.
    first = rig.record(gemini_daily_request_budget=4)

    assert first.stop is RecordStop.DAILY_BUDGET
    assert first.exit_code == ExitCode.PAUSED
    assert (first.recorded, first.remaining) == (2, 1)
    assert len(rig.lines()) == 2
    assert "Paused by the daily budget" in rig.out.getvalue()

    # The same day: still paused, and nothing is called.
    again = rig.record(gemini_daily_request_budget=4)
    assert again.stop is RecordStop.DAILY_BUDGET
    assert rig.models[-1].calls == []

    rig.clock.next_day()
    last = rig.record(gemini_daily_request_budget=4)

    assert last.stop is RecordStop.FINISHED
    assert last.exit_code == ExitCode.OK
    assert (last.recorded, last.skipped, last.remaining) == (1, 2, 0)
    assert len(rig.lines()) == 3
    # The paused job from yesterday was found again, not submitted twice.
    assert rig.reports() == 3


def test_rate_limit_waits_then_continues(rig: Rig) -> None:
    rig.dataset.rewrite(reports=rig.dataset.reports[:2])

    summary = rig.record(gemini_rpm=2)

    assert summary.stop is RecordStop.FINISHED
    assert len(rig.lines()) == 2
    assert len(rig.clock.sleeps) == 1
    assert 0 < rig.clock.sleeps[0] <= rig.settings.eval_record_max_wait_s


def test_a_long_wait_is_slept_in_capped_steps(rig: Rig) -> None:
    rig.dataset.rewrite(reports=rig.dataset.reports[:2])

    rig.record(gemini_rpm=2, eval_record_max_wait_s=20)

    assert len(rig.clock.sleeps) >= 2
    assert max(rig.clock.sleeps) <= 20


def test_invalid_output_is_recorded_as_a_failure(rig: Rig) -> None:
    rig.dataset.rewrite(reports=rig.dataset.reports[:1])
    broken = FakeVisionModel(["not json"] * 10, model_name=rig.settings.gemini_model)

    summary = rig.record(model=broken, queue_max_attempts=2)

    assert summary.exit_code == ExitCode.OK
    assert (summary.recorded, summary.failed, summary.remaining) == (0, 1, 0)
    assert rig.lines() == []
    (line,) = [json.loads(t) for t in rig.failures_path().read_text().splitlines()]
    assert line["error_code"] == "INVALID_OUTPUT"
    assert line["eval_id"] == "r001"
    s = rig.settings
    failures = read_failures(s.replay_cache_dir, model=s.replay_model, prompt_version="v1")
    assert failures == frozenset({rig.hash_of("r001")})

    # Recorded failures are skipped from then on...
    skipped = rig.record()
    assert skipped.skipped == 1
    assert rig.models[-1].calls == []

    # ...unless asked to retry them, which submits a new attempt.
    retried = rig.record(RecordOptions(retry_failures=True))
    assert retried.recorded == 1
    assert len(rig.lines()) == 1
    assert any(r.endswith(":r2") for r in rig.submission_ids())


def test_a_rejected_key_stops_with_exit_2_and_resumes_after_the_fix(rig: Rig) -> None:
    rejected = FakeVisionModel(
        [ModelAuthRejected("API key not valid", model=rig.settings.gemini_model)],
        model_name=rig.settings.gemini_model,
    )

    summary = rig.record(model=rejected)

    assert summary.stop is RecordStop.AUTH_REJECTED
    assert summary.exit_code == ExitCode.USAGE
    assert (summary.recorded, summary.remaining) == (0, 3)
    assert rig.lines() == []
    assert not rig.failures_path().exists()  # a bad key says nothing about the content
    assert "GEMINI_API_KEY" in rig.out.getvalue()

    fixed = rig.record()

    assert fixed.stop is RecordStop.FINISHED
    assert len(rig.lines()) == 3


def test_max_calls_stops_before_the_next_item(rig: Rig) -> None:
    summary = rig.record(RecordOptions(max_calls=2))

    assert summary.stop is RecordStop.MAX_CALLS
    assert summary.exit_code == ExitCode.PAUSED
    assert (summary.recorded, summary.remaining) == (1, 2)
    assert len(rig.models[-1].calls) + len(rig.embedders[-1].calls) == 2


def test_split_records_only_that_split(rig: Rig) -> None:
    summary = rig.record(RecordOptions(split=Split.TEST))

    assert summary.recorded == 1  # r004 is the one test-split report of the three
    assert [line["content_hash"] for line in rig.lines()] == [rig.hash_of("r004")]


def _tear_last_line(path: Path, keep: int = 40) -> int:
    """What a SIGKILL mid-write leaves: the last line cut off after `keep` bytes, with no
    newline. Returns the bytes left of that line (what the repair must drop)."""
    data = path.read_bytes()
    start = data.rstrip(b"\n").rfind(b"\n") + 1
    path.write_bytes(data[: start + keep])
    return keep


def test_a_torn_last_cache_line_is_cut_with_a_warning_and_recording_goes_on(rig: Rig) -> None:
    # Two of three recorded (2 calls each), then the second line is torn mid-write.
    rig.record(RecordOptions(max_calls=4))
    dropped = _tear_last_line(rig.cache_path())

    summary = rig.record()

    assert summary.stop is RecordStop.FINISHED
    assert (summary.recorded, summary.skipped, summary.remaining) == (2, 1, 0)
    out = rig.out.getvalue()
    assert rig.cache_path().name in out
    assert f"{dropped} bytes" in out
    # The torn report's job was already done: its line is written again with no new call.
    # Only the third report reaches the model.
    assert len(rig.models[-1].calls) == 1
    assert rig.cache_path().read_bytes().endswith(b"\n")
    assert len(rig.cache()) == 3
    assert rig.reports() == 3
    assert not any(r.endswith(":r2") for r in rig.submission_ids())


def test_a_torn_last_failures_line_is_cut_and_the_failure_recorded_again(rig: Rig) -> None:
    rig.dataset.rewrite(reports=rig.dataset.reports[:1])
    broken = FakeVisionModel(["not json"] * 10, model_name=rig.settings.gemini_model)
    rig.record(model=broken, queue_max_attempts=2)
    dropped = _tear_last_line(rig.failures_path(), keep=25)

    summary = rig.record()

    assert (summary.recorded, summary.failed) == (0, 1)
    assert rig.failures_path().name in rig.out.getvalue()
    assert f"{dropped} bytes" in rig.out.getvalue()
    assert rig.models[-1].calls == []
    s = rig.settings
    assert read_failures(
        s.replay_cache_dir, model=s.replay_model, prompt_version=s.prompt_version
    ) == frozenset({rig.hash_of("r001")})


def test_a_failed_job_without_a_failures_line_is_recorded_from_the_job(rig: Rig) -> None:
    # A crash between the job failing and its line being written.
    rig.dataset.rewrite(reports=rig.dataset.reports[:1])
    broken = FakeVisionModel(["not json"] * 10, model_name=rig.settings.gemini_model)
    rig.record(model=broken, queue_max_attempts=2)
    rig.failures_path().unlink()

    summary = rig.record()

    assert (summary.recorded, summary.failed) == (0, 1)
    assert rig.models[-1].calls == []
    assert rig.embedders[-1].calls == []
    assert not any(r.endswith(":r2") for r in rig.submission_ids())
    (line,) = [json.loads(t) for t in rig.failures_path().read_text().splitlines()]
    assert line["error_code"] == "INVALID_OUTPUT"


def test_the_cache_folder_is_fsynced_when_a_file_is_first_created(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    synced: list[Path] = []
    monkeypatch.setattr(record_module, "_fsync_directory", synced.append)

    rig.record()
    assert synced == [rig.cache_path().parent]

    rig.record()  # nothing new: no file is created, so no folder sync
    assert synced == [rig.cache_path().parent]


@pytest.mark.parametrize("model", ["", ".", "..", "../up", "a/b", "sp ace"])
def test_failures_file_name_refuses_an_unsafe_model_name(model: str) -> None:
    with pytest.raises(UnsafeModelName):
        failures_file_name(model, "v1")


@pytest.mark.parametrize("prompt_version", ["", ".", "..", "../up", "a/b"])
def test_failures_file_name_refuses_an_unsafe_prompt_version(prompt_version: str) -> None:
    with pytest.raises(UnsafeModelName, match="prompt version"):
        failures_file_name("gemini-model", prompt_version)


def test_torn_tail_repair_leaves_a_symlinked_file_alone(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere.txt"
    target.write_bytes(b"keep me\nhalf a li")
    link = tmp_path / "extractions-m-v1.jsonl"
    link.symlink_to(target)

    assert repair_torn_tail(link) == 0
    assert target.read_bytes() == b"keep me\nhalf a li"


def test_record_database_guard_refuses_the_test_database(
    tmp_path: Path, dataset: BuiltDataset
) -> None:
    settings = _base(tmp_path).model_copy(
        update={"record_database_url": _base(tmp_path).test_database_url}
    )
    out, err = io.StringIO(), io.StringIO()

    code = record_command(settings, RecordOptions(), dataset_dir=dataset.root, out=out, err=err)

    assert code == ExitCode.USAGE
    assert "_eval" in err.getvalue()


def test_record_refuses_a_missing_key_before_touching_a_database(
    tmp_path: Path, dataset: BuiltDataset
) -> None:
    # The record URL is left at its default: reaching it would create a database.
    settings = _base(tmp_path, gemini_api_key=None)
    err = io.StringIO()

    code = record_command(
        settings, RecordOptions(), dataset_dir=dataset.root, out=io.StringIO(), err=err
    )

    assert code == ExitCode.USAGE
    assert "GEMINI_API_KEY" in err.getvalue()


def test_record_settings_are_live_whatever_the_mode(tmp_path: Path) -> None:
    settings = record_settings(
        _base(tmp_path, extraction_mode="replay", worker_concurrency=4),
        media_dir=tmp_path / "media",
    )

    assert settings.extraction_mode == "live"
    assert settings.worker_concurrency == 1
    assert settings.simulator_token is not None


def test_failures_reader_names_a_bad_line(tmp_path: Path) -> None:
    directory = tmp_path / "cache"
    directory.mkdir()
    good = FailureLine.model_validate(
        {
            "content_hash": "a" * 64,
            "eval_id": "r001",
            "model": "m",
            "prompt_version": "v1",
            "error_code": "INVALID_OUTPUT",
            "recorded_at": "2026-12-24T10:00:00Z",
        }
    )
    path = directory / failures_file_name("m", "v1")
    path.write_text(good.model_dump_json() + "\n{not json}\n")

    with pytest.raises(FailuresFileError, match=rf"{path.name}:2"):
        read_failures(directory, model="m", prompt_version="v1")

    path.write_text(good.model_dump_json() + "\n")
    assert read_failures(directory, model="m", prompt_version="v1") == frozenset({"a" * 64})
    assert read_failures(directory, model="other", prompt_version="v1") == frozenset()
    assert read_failures(tmp_path / "missing", model="m", prompt_version="v1") == frozenset()


def test_cli_record_refuses_an_unsafe_database_before_connecting(
    tmp_path: Path, dataset: BuiltDataset
) -> None:
    from app.evals.__main__ import main

    settings = _base(tmp_path, record_database_url=_base(tmp_path).database_url)
    err = io.StringIO()

    code = main(
        ["record", "--dataset", str(dataset.root), "--split", "dev"],
        settings=settings,
        out=io.StringIO(),
        err=err,
    )

    assert code == ExitCode.USAGE
    assert "_eval" in err.getvalue()


def test_cli_record_rejects_a_zero_call_limit(tmp_path: Path) -> None:
    from app.evals.__main__ import main

    code = main(
        ["record", "--max-calls", "0"],
        settings=_base(tmp_path),
        out=io.StringIO(),
        err=io.StringIO(),
    )

    assert code == ExitCode.USAGE
