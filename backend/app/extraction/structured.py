"""Validate the model's JSON against the contract, repairing once.

A failed validation sends one repair request, carrying the errors, to the model that
answered. A second failure is final for this attempt: never a third call. If the budget
guard blocks the repair, the deferral still carries the first call, which was spent.
"""

import dataclasses
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.domain.enums import ExtractionErrorCode
from app.extraction.model_calls import CallFailed, ExtractionDeferred, ModelCaller, RoutedReply
from app.extraction.providers.base import ModelRequest
from app.extraction.schema import ExtractionOutput

Clock = Callable[[], float]


@dataclass(frozen=True, slots=True)
class ExtractionAttempt:
    output: ExtractionOutput
    model: str
    gemini_calls: int
    latency_ms: int
    repaired: bool


class ExtractionFailed(Exception):
    """The attempt produced no valid output. Carries what the failed row records."""

    def __init__(
        self,
        code: ExtractionErrorCode,
        message: str,
        *,
        model: str,
        gemini_calls: int,
        latency_ms: int,
        raw_output: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.model = model
        self.gemini_calls = gemini_calls
        self.latency_ms = latency_ms
        self.raw_output = raw_output


class InvalidOutput(ExtractionFailed):
    def __init__(
        self,
        *,
        raw_text: str,
        errors: list[str],
        model: str,
        gemini_calls: int,
        latency_ms: int,
    ) -> None:
        super().__init__(
            ExtractionErrorCode.INVALID_OUTPUT,
            f"{model} returned invalid output twice: {'; '.join(errors)}",
            model=model,
            gemini_calls=gemini_calls,
            latency_ms=latency_ms,
            raw_output={"raw_text": raw_text, "validation_errors": errors},
        )


def _errors(err: ValidationError) -> list[str]:
    return [
        f"{'.'.join(str(part) for part in e['loc']) or '(root)'}: {e['msg']}"
        for e in err.errors(include_url=False)
    ]


def _repair_request(request: ModelRequest, raw_text: str, errors: list[str]) -> ModelRequest:
    problems = "\n".join(f"- {e}" for e in errors)
    return dataclasses.replace(
        request,
        user=(
            f"{request.user}\n\nYour previous answer was not valid:\n{raw_text}\n\n"
            f"Problems:\n{problems}\n\n"
            "Answer again with only a JSON object that matches the response schema."
        ),
    )


class StructuredExtractor:
    def __init__(self, caller: ModelCaller, *, clock: Clock = time.monotonic) -> None:
        self._caller = caller
        self._clock = clock

    def extract(self, request: ModelRequest) -> ExtractionAttempt:
        started = self._clock()
        first = self._call(request, prefer=None, started=started, prior_calls=0)
        try:
            output = ExtractionOutput.model_validate_json(first.reply.text)
        except ValidationError as err:
            errors = _errors(err)
        else:
            return self._attempt(output, first, first.gemini_calls, started, repaired=False)

        try:
            repair = self._call(
                _repair_request(request, first.reply.text, errors),
                prefer=first.reply.model,
                started=started,
                prior_calls=first.gemini_calls,
            )
        except ExtractionDeferred as deferred:
            raise deferred.after(first.gemini_calls, model=first.reply.model) from deferred
        calls = first.gemini_calls + repair.gemini_calls
        try:
            output = ExtractionOutput.model_validate_json(repair.reply.text)
        except ValidationError as err:
            raise InvalidOutput(
                raw_text=repair.reply.text,
                errors=_errors(err),
                model=repair.reply.model,
                gemini_calls=calls,
                latency_ms=self._elapsed_ms(started),
            ) from err
        return self._attempt(output, repair, calls, started, repaired=True)

    def _call(
        self, request: ModelRequest, *, prefer: str | None, started: float, prior_calls: int
    ) -> RoutedReply:
        try:
            return self._caller.generate(request, prefer=prefer)
        except CallFailed as err:
            raise ExtractionFailed(
                err.cause.code,
                str(err.cause),
                model=err.cause.model,
                gemini_calls=prior_calls + err.gemini_calls,
                latency_ms=self._elapsed_ms(started),
            ) from err

    def _attempt(
        self,
        output: ExtractionOutput,
        routed: RoutedReply,
        calls: int,
        started: float,
        *,
        repaired: bool,
    ) -> ExtractionAttempt:
        return ExtractionAttempt(
            output=output,
            model=routed.reply.model,
            gemini_calls=calls,
            latency_ms=self._elapsed_ms(started),
            repaired=repaired,
        )

    def _elapsed_ms(self, started: float) -> int:
        return round((self._clock() - started) * 1000)
