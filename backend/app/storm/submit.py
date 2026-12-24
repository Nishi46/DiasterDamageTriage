"""The storm submitter: sends a `StormPlan` to the intake API at its scheduled times.

Each planned report goes out once as `sim:<run_id>:<n>` (multipart, the dataset item's text
and photo bytes as stored, the plan's GPS position and `simulated_received_at`, and the
simulator token), and each planned resubmit sends the same ID again. A connection error is
retried with the same ID, which is safe because intake is idempotent by
`client_submission_id`. Any HTTP answer, 2xx or not, is final and tallied.

`concurrency` threads take sends in schedule order; `speed` divides the real-time schedule
only (the simulated `received_at` never changes). The clock and the sleeper are injectable so
tests run on a fake clock. Works with an `httpx.Client` or FastAPI's `TestClient`.
"""

import queue
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Any, Final, Protocol

import httpx

from app.domain.enums import LocationSource, SourceType
from app.evals.dataset import DatasetReport
from app.evals.harness import REPORTS_PATH, SIMULATOR_TOKEN_HEADER, form_fields
from app.storm.generate import StormPlan, StormReport
from app.storm.types import Rejection, SubmitTally

__all__ = ["SIMULATOR_TOKEN_HEADER", "SubmitError", "Submitter", "client_submission_id"]

SUBMISSION_ID_PREFIX: Final = "sim"
DEFAULT_MAX_SEND_ATTEMPTS: Final = 5
DEFAULT_RETRY_DELAY_S: Final = 0.5
# How much of a rejected answer's body the tally keeps.
REJECTION_DETAIL_CHARS: Final = 300
_JPEG: Final = "image/jpeg"
_ACCEPTED = frozenset({HTTPStatus.CREATED, HTTPStatus.OK})

Clock = Callable[[], float]
Sleeper = Callable[[float], None]
# A dropped or refused connection: retried with the same ID. Any HTTP answer is final.
RETRYABLE_ERRORS: Final[tuple[type[Exception], ...]] = (httpx.TransportError,)


class IntakeResponse(Protocol):
    @property
    def status_code(self) -> int: ...

    @property
    def text(self) -> str: ...

    def json(self) -> Any: ...


class IntakeClient(Protocol):
    """An `httpx.Client` against the running api, or FastAPI's `TestClient` in tests (which
    is built on a different httpx, so the two share only this shape)."""

    def post(
        self,
        url: str,
        *,
        data: Mapping[str, str],
        files: Mapping[str, tuple[str, bytes, str]],
        headers: Mapping[str, str],
    ) -> IntakeResponse: ...


class SubmitError(ValueError):
    """The submitter can't run as asked (bad options, content missing from the plan)."""


def client_submission_id(run_id: str, index: int) -> str:
    return f"{SUBMISSION_ID_PREFIX}:{run_id}:{index}"


def run_prefix(run_id: str) -> str:
    """The `client_submission_id` prefix every report of the run shares (for the checks)."""
    return f"{SUBMISSION_ID_PREFIX}:{run_id}:"


@dataclass(frozen=True, slots=True)
class _Send:
    at_s: float
    report: StormReport
    first: bool


class _Tally:
    """The mutable tally the threads share; `freeze` turns it into a `SubmitTally`."""

    def __init__(self, planned: int) -> None:
        self.planned = planned
        self.lock = threading.Lock()
        self.accepted: dict[str, uuid.UUID] = {}
        self.created: Counter[str] = Counter()
        self.conflicting: set[str] = set()
        self.rejections: list[Rejection] = []
        self.status_counts: Counter[int] = Counter()
        self.first_sent_at: dict[int, float] = {}
        self.firsts_done = 0
        self.resubmits_sent = 0
        self.connection_retries = 0

    def freeze(self) -> SubmitTally:
        return SubmitTally(
            planned=self.planned,
            accepted=dict(self.accepted),
            rejections=tuple(sorted(self.rejections, key=lambda r: r.client_submission_id)),
            status_counts=dict(self.status_counts),
            created_twice=tuple(sorted(i for i, n in self.created.items() if n > 1)),
            conflicting_ids=tuple(sorted(self.conflicting)),
            resubmits_sent=self.resubmits_sent,
            connection_retries=self.connection_retries,
            first_sent_at_s=tuple(self.first_sent_at[i] for i in sorted(self.first_sent_at)),
        )


class Submitter:
    def __init__(
        self,
        client: IntakeClient,
        token: str,
        plan: StormPlan,
        *,
        run_id: str,
        content: Mapping[str, DatasetReport],
        photos_dir: Path,
        concurrency: int = 1,
        speed: float = 1.0,
        clock: Clock = time.monotonic,
        sleeper: Sleeper = time.sleep,
        on_progress: Callable[[int], None] | None = None,
        max_send_attempts: int = DEFAULT_MAX_SEND_ATTEMPTS,
        retry_delay_s: float = DEFAULT_RETRY_DELAY_S,
    ) -> None:
        """`on_progress(n)` is called from a sender thread after the n-th first send is
        answered; it must return quickly (start a thread for anything slow, like chaos)."""
        if concurrency < 1:
            raise SubmitError("concurrency must be at least 1")
        if not speed > 0:
            raise SubmitError("speed must be positive")
        if max_send_attempts < 1:
            raise SubmitError("max_send_attempts must be at least 1")
        missing = sorted({r.content_eval_id for r in plan.reports} - set(content))
        if missing:
            raise SubmitError(f"The plan uses content that wasn't given: {', '.join(missing)}")
        self._client = client
        self._headers = {SIMULATOR_TOKEN_HEADER: token}
        self._plan = plan
        self._run_id = run_id
        self._content = content
        self._concurrency = concurrency
        self._speed = speed
        self._clock = clock
        self._sleeper = sleeper
        self._on_progress = on_progress
        self._max_send_attempts = max_send_attempts
        self._retry_delay_s = retry_delay_s
        # Read every photo once, before the clock starts.
        self._photos: dict[str, bytes] = {}
        for eval_id in {r.content_eval_id for r in plan.reports}:
            photo = content[eval_id].photo
            if photo is not None:
                self._photos[eval_id] = (photos_dir / photo).read_bytes()

    def _schedule(self) -> list[_Send]:
        by_index = {r.index: r for r in self._plan.reports}
        sends = [_Send(r.offset_s / self._speed, r, True) for r in self._plan.reports]
        sends += [
            _Send(rs.offset_s / self._speed, by_index[rs.report_index], False)
            for rs in self._plan.resubmits
        ]
        sends.sort(key=lambda s: (s.at_s, not s.first, s.report.index))
        return sends

    def _request(
        self, report: StormReport
    ) -> tuple[dict[str, str], dict[str, tuple[str, bytes, str]]]:
        item = self._content[report.content_eval_id]
        located = item.model_copy(
            update={
                "lat": report.lat,
                "lon": report.lon,
                "accuracy_m": report.accuracy_m,
                "location_source": LocationSource.GPS,
            }
        )
        fields = form_fields(
            located,
            client_submission_id=client_submission_id(self._run_id, report.index),
            received=report.received_at,
            source=SourceType.SIMULATOR,
        )
        files = {}
        if item.photo is not None:
            files["photo"] = (item.photo, self._photos[report.content_eval_id], _JPEG)
        return fields, files

    def _post(self, send: _Send, tally: _Tally) -> IntakeResponse | None:
        fields, files = self._request(send.report)
        for attempt in range(1, self._max_send_attempts + 1):
            try:
                return self._client.post(
                    REPORTS_PATH, data=fields, files=files, headers=self._headers
                )
            except RETRYABLE_ERRORS:
                if attempt == self._max_send_attempts:
                    return None
                with tally.lock:
                    tally.connection_retries += 1
                self._sleeper(self._retry_delay_s)
        return None

    def _send(self, send: _Send, started: float, tally: _Tally) -> None:
        delay = started + send.at_s - self._clock()
        if delay > 0:
            self._sleeper(delay)
        sent_at = self._clock() - started
        submission_id = client_submission_id(self._run_id, send.report.index)
        response = self._post(send, tally)
        with tally.lock:
            if send.first:
                tally.first_sent_at[send.report.index] = sent_at
                tally.firsts_done += 1
                done = tally.firsts_done
            else:
                tally.resubmits_sent += 1
            if response is None:
                tally.rejections.append(
                    Rejection(
                        submission_id, None, "no answer: every attempt hit a connection error"
                    )
                )
            else:
                self._record(submission_id, response, tally)
        if send.first and self._on_progress is not None:
            self._on_progress(done)

    @staticmethod
    def _record(submission_id: str, response: IntakeResponse, tally: _Tally) -> None:
        """Called with the tally lock held."""
        status = response.status_code
        tally.status_counts[status] += 1
        if status not in _ACCEPTED:
            detail = response.text[:REJECTION_DETAIL_CHARS]
            tally.rejections.append(Rejection(submission_id, status, detail))
            return
        report_id = uuid.UUID(response.json()["report_id"])
        if status == HTTPStatus.CREATED:
            tally.created[submission_id] += 1
        known = tally.accepted.setdefault(submission_id, report_id)
        if known != report_id:
            tally.conflicting.add(submission_id)

    def run(self) -> SubmitTally:
        """Send everything, wait for every answer, and return the tally. A bug in a sender
        thread (anything but a connection error) is raised here after the rest finish."""
        tally = _Tally(planned=len(self._plan.reports))
        work: queue.SimpleQueue[_Send] = queue.SimpleQueue()
        for send in self._schedule():
            work.put(send)
        errors: list[BaseException] = []
        started = self._clock()

        def sender() -> None:
            while True:
                try:
                    send = work.get_nowait()
                except queue.Empty:
                    return
                try:
                    self._send(send, started, tally)
                except Exception as err:  # surfaced by run() after the join
                    with tally.lock:
                        errors.append(err)

        threads = [
            threading.Thread(target=sender, name=f"storm-submit-{n}", daemon=True)
            for n in range(self._concurrency)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if errors:
            raise errors[0]
        return tally.freeze()
