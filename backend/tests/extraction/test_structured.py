import copy
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest

from app.domain.enums import ExtractionErrorCode, ExtractionPauseReason
from app.extraction.model_calls import ExtractionDeferred, RoutedReply, SingleModelCaller
from app.extraction.providers.base import (
    ModelRateLimited,
    ModelReply,
    ModelRequest,
    ModelRequestRejected,
    ModelSafetyBlocked,
)
from app.extraction.schema import provider_json_schema
from app.extraction.structured import (
    ExtractionFailed,
    InvalidOutput,
    StructuredExtractor,
)
from tests.extraction.fakes import VALID_OUTPUT, FakeVisionModel


def _request() -> ModelRequest:
    return ModelRequest(
        system="system", user="Report text: tree down", response_schema=provider_json_schema()
    )


def _clock(*readings: float) -> Iterator[float]:
    return iter(readings)


def _extractor(model: FakeVisionModel, clock: Iterator[float] | None = None) -> StructuredExtractor:
    ticks = clock if clock is not None else iter(float(i) for i in range(100))
    return StructuredExtractor(SingleModelCaller(model), clock=lambda: next(ticks))


def _bad_enum() -> dict[str, Any]:
    output = copy.deepcopy(VALID_OUTPUT)
    output["damage_type"] = "earthquake"
    return output


def test_valid_first_answer() -> None:
    model = FakeVisionModel([VALID_OUTPUT], model_name="gemini-2.5-flash")

    attempt = _extractor(model, _clock(1.0, 1.25)).extract(_request())

    assert attempt.output.damage_type == "fallen_tree"
    assert attempt.model == "gemini-2.5-flash"
    assert attempt.gemini_calls == 1
    assert attempt.repaired is False
    assert attempt.latency_ms == 250
    assert len(model.calls) == 1


def test_invalid_json_then_valid_repair() -> None:
    model = FakeVisionModel(["{not json", VALID_OUTPUT])

    attempt = _extractor(model).extract(_request())

    assert attempt.repaired is True
    assert attempt.gemini_calls == 2
    assert len(model.calls) == 2


def test_bad_enum_then_valid_repair() -> None:
    model = FakeVisionModel([_bad_enum(), VALID_OUTPUT])

    attempt = _extractor(model).extract(_request())

    assert attempt.repaired is True
    assert attempt.output.damage_type == "fallen_tree"


def test_repair_request_carries_the_errors_and_the_photo() -> None:
    model = FakeVisionModel([_bad_enum(), VALID_OUTPUT])
    request = ModelRequest(
        system="system",
        user="Report text: tree down",
        response_schema=provider_json_schema(),
        photo=b"jpeg",
        photo_mime_type="image/jpeg",
    )

    _extractor(model).extract(request)

    repair = model.calls[1]
    assert "damage_type" in repair.user
    assert "earthquake" in repair.user
    assert repair.user.startswith(request.user)
    assert repair.photo == b"jpeg"
    assert repair.system == request.system


def test_invalid_twice_raises_after_two_calls() -> None:
    model = FakeVisionModel(["{not json", _bad_enum(), VALID_OUTPUT])

    with pytest.raises(InvalidOutput) as caught:
        _extractor(model, _clock(0.0, 2.0)).extract(_request())

    failure = caught.value
    assert len(model.calls) == 2
    assert failure.code is ExtractionErrorCode.INVALID_OUTPUT
    assert failure.gemini_calls == 2
    assert failure.latency_ms == 2000
    assert failure.raw_output is not None
    assert "earthquake" in failure.raw_output["raw_text"]
    assert any("damage_type" in e for e in failure.raw_output["validation_errors"])


def test_provider_error_on_first_call_is_reported_with_its_code() -> None:
    model = FakeVisionModel([ModelRequestRejected("400 bad", model="gemini-2.5-flash")])

    with pytest.raises(ExtractionFailed) as caught:
        _extractor(model).extract(_request())

    assert caught.value.code is ExtractionErrorCode.MODEL_REQUEST_REJECTED
    assert caught.value.gemini_calls == 1
    assert caught.value.raw_output is None
    assert caught.value.model == "gemini-2.5-flash"


def test_rate_limit_with_no_fallback_is_no_model_available() -> None:
    model = FakeVisionModel([ModelRateLimited("429", model="gemini-2.5-flash")])

    with pytest.raises(ExtractionFailed) as caught:
        _extractor(model).extract(_request())

    assert caught.value.code is ExtractionErrorCode.NO_MODEL_AVAILABLE


def test_safety_block_is_reported() -> None:
    model = FakeVisionModel([ModelSafetyBlocked("blocked", model="gemini-2.5-flash")])

    with pytest.raises(ExtractionFailed) as caught:
        _extractor(model).extract(_request())

    assert caught.value.code is ExtractionErrorCode.SAFETY_BLOCKED


def test_gemini_calls_are_summed_when_the_repair_call_fails() -> None:
    model = FakeVisionModel(["{not json", ModelRateLimited("429", model="gemini-2.5-flash")])

    with pytest.raises(ExtractionFailed) as caught:
        _extractor(model).extract(_request())

    assert caught.value.gemini_calls == 2
    assert caught.value.code is ExtractionErrorCode.NO_MODEL_AVAILABLE


def test_non_gemini_model_counts_no_gemini_calls() -> None:
    model = FakeVisionModel([VALID_OUTPUT], model_name="ollama/llama3.2-vision")
    extractor = StructuredExtractor(SingleModelCaller(model, counts_as_gemini=False))

    assert extractor.extract(_request()).gemini_calls == 0


class _AnswersThenDefers:
    """Answers the first call with invalid JSON; the budget guard then blocks the repair."""

    def __init__(self) -> None:
        self.calls = 0

    def generate(self, request: ModelRequest, *, prefer: str | None = None) -> RoutedReply:
        self.calls += 1
        if self.calls == 1:
            return RoutedReply(ModelReply(text="{bad", model="gemini-2.5-flash"), gemini_calls=1)
        raise ExtractionDeferred(ExtractionPauseReason.DAILY_BUDGET, RESUMES_AT)


RESUMES_AT = datetime(2026, 12, 24, tzinfo=UTC)


def test_a_repair_the_guard_blocks_still_counts_the_first_call() -> None:
    caller = _AnswersThenDefers()

    with pytest.raises(ExtractionDeferred) as caught:
        StructuredExtractor(caller).extract(_request())

    assert caller.calls == 2
    assert caught.value.gemini_calls == 1
    assert caught.value.model == "gemini-2.5-flash"
    assert caught.value.reason is ExtractionPauseReason.DAILY_BUDGET
    assert caught.value.resumes_at == RESUMES_AT


def test_a_first_call_the_guard_blocks_counts_nothing() -> None:
    class Blocked:
        def generate(self, request: ModelRequest, *, prefer: str | None = None) -> RoutedReply:
            raise ExtractionDeferred(ExtractionPauseReason.RATE_LIMIT, RESUMES_AT)

    with pytest.raises(ExtractionDeferred) as caught:
        StructuredExtractor(Blocked()).extract(_request())

    assert caught.value.gemini_calls == 0
    assert caught.value.model is None
