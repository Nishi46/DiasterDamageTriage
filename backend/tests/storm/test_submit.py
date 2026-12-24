"""Task 24: the storm submitter, against the real intake API on a `TestClient` (no socket)."""

import threading
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.evals.dataset import PHOTOS_DIR, DatasetReport
from app.models.reports import Report
from app.rate_limit import RateLimiter
from app.storm.checks import CheckName, evaluate
from app.storm.generate import ContentItem, Resubmit, StormParams, StormPlan, generate
from app.storm.submit import IntakeClient, Submitter, client_submission_id
from app.storm.types import StormRepoResults
from tests.evals.helpers import BBOX, build_dataset
from tests.test_reports_api import build_app

TOKEN = "storm-submitter-test-token-0123456789"
RUN_ID = "t24"
START = datetime(2026, 1, 15, 8, 0, tzinfo=UTC)


class FakeClock:
    """Time moves only when someone sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []
        self._lock = threading.Lock()

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        with self._lock:
            self.sleeps.append(seconds)
            self.now += seconds


@pytest.fixture
def dataset(tmp_path: Path) -> tuple[Path, dict[str, DatasetReport]]:
    built = build_dataset(tmp_path / "dataset")
    content = {r.eval_id: r for r in built.reports if r.label.damage_type is not None}
    return built.root / PHOTOS_DIR, content


@pytest.fixture
def client(session_factory: sessionmaker[Session], tmp_path: Path) -> Iterator[TestClient]:
    app = build_app(
        session_factory, tmp_path / "media", RateLimiter({"intake": 10}), simulator_token=TOKEN
    )
    with TestClient(app) as opened:
        yield opened


def _plan(
    content: dict[str, DatasetReport], reports: int, rate: float = 0.0, **kw: Any
) -> StormPlan:
    pool = [ContentItem(r.eval_id, r.label.damage_type) for r in content.values()]
    params = StormParams(
        reports=reports, duration_s=kw.pop("duration_s", 1.0), start=START, resubmit_rate=rate
    )
    return generate(params, pool, BBOX, seed=kw.pop("seed", 7))


def _submitter(
    client: IntakeClient,
    plan: StormPlan,
    dataset: tuple[Path, dict[str, DatasetReport]],
    **kw: Any,
) -> Submitter:
    photos_dir, content = dataset
    return Submitter(
        client,
        kw.pop("token", TOKEN),
        plan,
        run_id=kw.pop("run_id", RUN_ID),
        content=content,
        photos_dir=photos_dir,
        **kw,
    )


def _stored(session: Session) -> int:
    pattern = f"sim:{RUN_ID}:%"
    query = select(func.count()).select_from(Report)
    return session.scalar(query.where(Report.client_submission_id.like(pattern))) or 0


def test_ten_planned_and_two_resubmits_give_ten_reports(
    client: TestClient, dataset: tuple[Path, dict[str, DatasetReport]], session: Session
) -> None:
    plan = _plan(dataset[1], 10, rate=0.2)
    assert len(plan.resubmits) == 2
    clock = FakeClock()
    tally = _submitter(client, plan, dataset, concurrency=2, clock=clock, sleeper=clock.sleep).run()

    assert tally.planned == 10
    assert len(tally.accepted) == 10
    assert set(tally.accepted) == {client_submission_id(RUN_ID, i) for i in range(10)}
    assert tally.status_counts == {201: 10, 200: 2}
    assert tally.resubmits_sent == 2
    assert tally.conflicting_ids == ()
    assert tally.created_twice == ()
    assert tally.rejections == ()
    assert _stored(session) == 10
    stored_ids = set(session.scalars(select(Report.id)).all())
    assert tally.accepted_report_ids == stored_ids


def test_the_submitted_fields_follow_the_plan(
    client: TestClient, dataset: tuple[Path, dict[str, DatasetReport]], session: Session
) -> None:
    plan = _plan(dataset[1], 3)
    clock = FakeClock()
    tally = _submitter(client, plan, dataset, clock=clock, sleeper=clock.sleep).run()
    for planned in plan.reports:
        report = session.get(Report, tally.accepted[client_submission_id(RUN_ID, planned.index)])
        assert report is not None
        assert report.source == "simulator"
        assert report.received_at == planned.received_at
        assert report.location_accuracy_m == pytest.approx(planned.accuracy_m)
        item = dataset[1][planned.content_eval_id]
        assert report.text == item.text
        assert (report.photo_key is not None) == (item.photo is not None)


def test_concurrent_same_id_gives_one_report(
    client: TestClient, dataset: tuple[Path, dict[str, DatasetReport]], session: Session
) -> None:
    for attempt in range(3):
        plan = _plan(dataset[1], 1, seed=attempt)
        plan = replace(plan, resubmits=(Resubmit(0, plan.reports[0].offset_s),))
        run_id = f"{RUN_ID}c{attempt}"
        photos_dir, content = dataset
        tally = Submitter(
            client,
            TOKEN,
            plan,
            run_id=run_id,
            content=content,
            photos_dir=photos_dir,
            concurrency=2,
        ).run()
        assert sorted(tally.status_counts.items()) == [(200, 1), (201, 1)]
        assert len(tally.accepted) == 1
        assert tally.conflicting_ids == ()
        assert tally.created_twice == ()
        count = select(func.count()).select_from(Report)
        stored = session.scalar(count.where(Report.client_submission_id.like(f"sim:{run_id}:%")))
        assert stored == 1


class FlakyClient(TestClient):
    """Drops the connection for the first `failures` posts, then behaves."""

    def __init__(self, *args: Any, failures: int, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.failures = failures

    def post(self, *args: Any, **kwargs: Any) -> Any:
        if self.failures > 0:
            self.failures -= 1
            # The real runner's client is an `httpx.Client`, so it raises httpx's errors.
            raise httpx.ConnectError("connection refused")
        return super().post(*args, **kwargs)


def test_a_connection_error_is_retried_with_the_same_id(
    client: TestClient, dataset: tuple[Path, dict[str, DatasetReport]], session: Session
) -> None:
    flaky = FlakyClient(client.app, failures=1)
    plan = _plan(dataset[1], 1)
    clock = FakeClock()
    tally = _submitter(
        flaky, plan, dataset, clock=clock, sleeper=clock.sleep, retry_delay_s=0.25
    ).run()
    assert tally.connection_retries == 1
    assert 0.25 in clock.sleeps
    assert list(tally.accepted) == [client_submission_id(RUN_ID, 0)]
    assert tally.rejections == ()
    assert _stored(session) == 1


def test_a_connection_that_never_comes_back_is_a_rejection(
    client: TestClient, dataset: tuple[Path, dict[str, DatasetReport]], session: Session
) -> None:
    flaky = FlakyClient(client.app, failures=100)
    plan = _plan(dataset[1], 1)
    clock = FakeClock()
    tally = _submitter(
        flaky, plan, dataset, clock=clock, sleeper=clock.sleep, max_send_attempts=3
    ).run()
    assert tally.accepted == {}
    assert tally.connection_retries == 2
    assert [(r.client_submission_id, r.status) for r in tally.rejections] == [
        (client_submission_id(RUN_ID, 0), None)
    ]
    assert _stored(session) == 0


def test_a_non_2xx_answer_is_tallied_not_retried(
    client: TestClient, dataset: tuple[Path, dict[str, DatasetReport]], session: Session
) -> None:
    plan = _plan(dataset[1], 2)
    clock = FakeClock()
    tally = _submitter(client, plan, dataset, token="wrong", clock=clock, sleeper=clock.sleep).run()
    assert tally.accepted == {}
    assert tally.status_counts == {422: 2}
    assert {r.status for r in tally.rejections} == {422}
    assert all(r.detail for r in tally.rejections)
    assert _stored(session) == 0


def test_speed_10_finishes_in_a_tenth_of_the_planned_time(
    client: TestClient, dataset: tuple[Path, dict[str, DatasetReport]]
) -> None:
    plan = _plan(dataset[1], 6, rate=0.34, duration_s=120.0)
    last = max([r.offset_s for r in plan.reports] + [r.offset_s for r in plan.resubmits])
    elapsed = {}
    for speed in (1.0, 10.0):
        clock = FakeClock()
        tally = _submitter(
            client, plan, dataset, speed=speed, clock=clock, sleeper=clock.sleep, run_id=f"s{speed}"
        ).run()
        assert len(tally.accepted) == 6
        elapsed[speed] = clock.now
        firsts = [r.offset_s / speed for r in plan.reports]
        assert list(tally.first_sent_at_s) == pytest.approx(firsts)
    assert elapsed[10.0] == pytest.approx(last / 10.0)
    assert elapsed[1.0] == pytest.approx(last)


def test_progress_counts_first_sends_for_the_chaos_trigger(
    client: TestClient, dataset: tuple[Path, dict[str, DatasetReport]]
) -> None:
    plan = _plan(dataset[1], 5, rate=0.4)
    seen: list[int] = []
    clock = FakeClock()
    _submitter(
        client, plan, dataset, clock=clock, sleeper=clock.sleep, on_progress=seen.append
    ).run()
    assert seen == [1, 2, 3, 4, 5]


class _ScriptedResponse:
    def __init__(self, status_code: int, report_id: uuid.UUID) -> None:
        self.status_code = status_code
        self._report_id = report_id

    @property
    def text(self) -> str:
        return f'{{"report_id": "{self._report_id}"}}'

    def json(self) -> Any:
        return {"report_id": str(self._report_id)}


class ScriptedClient:
    """Answers each post with the next scripted (status, report_id): an intake that broke
    idempotency, which the real one never does."""

    def __init__(self, answers: list[tuple[int, uuid.UUID]]) -> None:
        self._answers = list(answers)

    def post(
        self,
        url: str,
        *,
        data: Mapping[str, str],
        files: Mapping[str, tuple[str, bytes, str]],
        headers: Mapping[str, str],
    ) -> _ScriptedResponse:
        return _ScriptedResponse(*self._answers.pop(0))


def _one_report_sent_twice(content: dict[str, DatasetReport]) -> StormPlan:
    plan = _plan(content, 1)
    return replace(plan, resubmits=(Resubmit(0, plan.reports[0].offset_s + 0.5),))


def test_one_id_answered_201_twice_is_tallied_and_fails_accepted_equals_stored(
    dataset: tuple[Path, dict[str, DatasetReport]],
) -> None:
    report_id = uuid.uuid4()
    client = ScriptedClient([(201, report_id), (201, report_id)])
    clock = FakeClock()

    tally = _submitter(
        client, _one_report_sent_twice(dataset[1]), dataset, clock=clock, sleeper=clock.sleep
    ).run()

    submission_id = client_submission_id(RUN_ID, 0)
    assert tally.created_twice == (submission_id,)
    assert tally.conflicting_ids == ()
    report = evaluate(tally, StormRepoResults(stored_report_ids=frozenset({report_id})), 0)
    assert report.failed_checks == (CheckName.ACCEPTED_EQUALS_STORED,)
    [check] = [c for c in report.checks if c.name is CheckName.ACCEPTED_EQUALS_STORED]
    assert check.details == (f"one ID created two rows: {submission_id}",)


def test_one_id_answered_with_two_report_ids_is_tallied_and_fails_accepted_equals_stored(
    dataset: tuple[Path, dict[str, DatasetReport]],
) -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    client = ScriptedClient([(201, first), (200, second)])
    clock = FakeClock()

    tally = _submitter(
        client, _one_report_sent_twice(dataset[1]), dataset, clock=clock, sleeper=clock.sleep
    ).run()

    submission_id = client_submission_id(RUN_ID, 0)
    assert tally.conflicting_ids == (submission_id,)
    assert tally.created_twice == ()
    assert tally.accepted == {submission_id: first}
    report = evaluate(tally, StormRepoResults(stored_report_ids=frozenset({first})), 0)
    assert report.failed_checks == (CheckName.ACCEPTED_EQUALS_STORED,)
    [check] = [c for c in report.checks if c.name is CheckName.ACCEPTED_EQUALS_STORED]
    assert check.details == (f"one ID answered with two report IDs: {submission_id}",)
