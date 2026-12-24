"""Runs the extraction graph for one report and owns its transactions.

Reads happen in short sessions; no transaction stays open across a model call. The
writes are two transactions, and a run does at most one of them:
- `persist_and_place`: the succeeded extraction plus its incident placement, committed
  together, so a report is never extracted without being placed (or placed twice);
- `fail_attempt`: the failed row, plus an unclassified placement on the final attempt
  (or on a failure that ends the job, such as a rejected API key).

A run the budget guard defers writes the extraction pause and refunds the attempt. If it
had already called Gemini (a first answer whose repair was blocked, or a generation whose
embedding was), it also writes a failed row with code DEFERRED that records those calls,
so the budget counts them; a deferral before any call writes no row.

When the embedding is what was stopped, that row also keeps the valid answer, and the
next run of the report reuses it instead of paying for another generation. Gemini 429s on
embeddings defer a job at most `EMBEDDING_MAX_DEFERRALS` times; after that each one fails
the attempt, so a quota that stays exhausted ends the job through the attempt limit (the
final attempt places the report unclassified).

The manager never touches the queue. It returns an `ExtractionResult`, and the worker's
handler turns that into exactly one queue call.
"""

import logging
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.errors import is_unique_violation
from app.domain.enums import ExtractionErrorCode, ExtractionMode, ExtractionPauseReason
from app.domain.extraction_records import (
    NO_MODEL,
    NewFailedExtraction,
    NewSucceededExtraction,
    saved_generation_raw_output,
)
from app.extraction.graph import ExtractionGraph, ExtractionState, build_graph
from app.extraction.inputs import PhotoUnreadable, ReportInputLoader
from app.extraction.model_calls import EmbeddingCaller, EmbeddingCallFailed, ExtractionDeferred
from app.extraction.prompts import Prompt, render
from app.extraction.providers.base import EMBEDDING_DIMENSIONS
from app.extraction.replay_cache import CacheLine, ReplayCache
from app.extraction.structured import ExtractionAttempt, ExtractionFailed, StructuredExtractor
from app.managers.placement_protocols import IncidentPipeline
from app.repositories.extraction_pause_repository import ExtractionPauseRepository
from app.repositories.extraction_repository import ExtractionRepository
from app.repositories.incident_repository import IncidentRepository

logger = logging.getLogger(__name__)

# The two unique indexes a concurrent run of the same report trips. Only these mean
# "another run won"; any other integrity error is a real failure and is re-raised.
SUCCEEDED_EXTRACTION_UNIQUE_INDEX = "idx_report_extractions_succeeded_unique"
ACTIVE_LINK_UNIQUE_INDEX = "idx_incident_reports_report_id_unique"


# Failures no retry can fix: a rejected API key (until a person acts), and a replay miss
# (the cache can't change mid-run, R5). The attempt ends the job at once, so it is also
# treated as the last attempt: the report is placed unclassified.
JOB_ENDING_ERROR_CODES = frozenset(
    {ExtractionErrorCode.MODEL_AUTH_REJECTED, ExtractionErrorCode.REPLAY_CACHE_MISS}
)


def _lost_race(err: IntegrityError) -> bool:
    return is_unique_violation(err, SUCCEEDED_EXTRACTION_UNIQUE_INDEX, ACTIVE_LINK_UNIQUE_INDEX)


class ExtractionOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    ALREADY_DONE = "already_done"
    SKIPPED_DELETED = "skipped_deleted"
    FAILED = "failed"
    DEFERRED = "deferred"
    LEASE_LOST = "lease_lost"


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    outcome: ExtractionOutcome
    extraction_id: uuid.UUID | None = None
    incident_id: uuid.UUID | None = None
    error_code: ExtractionErrorCode | None = None
    error_message: str | None = None
    deferred_until: datetime | None = None
    pause_reason: ExtractionPauseReason | None = None

    @property
    def ends_job(self) -> bool:
        """The failure can't succeed on retry, so the queue should fail the job now."""
        return self.error_code in JOB_ENDING_ERROR_CODES

    @property
    def queue_error(self) -> str:
        """The `last_error` text for a failed attempt: "<CODE>: <message>"."""
        return f"{self.error_code}: {self.error_message}"


def _finished(outcome: ExtractionOutcome, **fields: Any) -> dict[str, Any]:
    return {"finished": True, "outcome": outcome, **fields}


class ExtractionManager:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        settings: Settings,
        prompt: Prompt,
        extractor: StructuredExtractor,
        embedder: EmbeddingCaller,
        inputs: ReportInputLoader,
        pipeline: IncidentPipeline,
        replay_cache: ReplayCache | None = None,
    ) -> None:
        if embedder.model_name != settings.embedding_model:
            raise ValueError(
                f"Embedder {embedder.model_name!r} doesn't match EMBEDDING_PROVIDER's model "
                f"{settings.embedding_model!r}"
            )
        self._session_factory = session_factory
        self._settings = settings
        self._prompt = prompt
        self._extractor = extractor
        self._embedder = embedder
        self._inputs = inputs
        self._pipeline = pipeline
        # Read only in replay mode: live mode (which `evals record` uses) must answer fresh.
        self._replay_cache = replay_cache
        self._graph: ExtractionGraph = build_graph(self)

    def process(
        self,
        report_id: uuid.UUID,
        *,
        attempt: int,
        max_attempts: int,
        lease_lost: threading.Event,
    ) -> ExtractionResult:
        state = self._graph.invoke(
            {
                "report_id": report_id,
                "attempt": attempt,
                "max_attempts": max_attempts,
                "lease_lost": lease_lost,
                "started_at": time.monotonic(),
            }
        )
        failure = state.get("failure")
        return ExtractionResult(
            outcome=ExtractionOutcome(state["outcome"]),
            extraction_id=state.get("extraction_id"),
            incident_id=state.get("incident_id"),
            error_code=state.get("error_code") or (failure.code if failure else None),
            error_message=state.get("error_message") or (failure.message if failure else None),
            deferred_until=state.get("deferred_until"),
            pause_reason=state.get("pause_reason"),
        )

    def place_unclassified(self, report_id: uuid.UUID) -> uuid.UUID | None:
        """Places the report with no extraction, unless it is already placed.

        The worker calls this when a run crashes (or its payload is unreadable) on the final
        attempt, so the report still reaches the dispatcher. Returns the report's incident,
        or None when the report is missing or deleted.
        """
        with self._session_factory() as session:
            report = ExtractionRepository(session).load_report(report_id)
            if report is None or report.deleted:
                return None
            incidents = IncidentRepository(session)
            existing = incidents.active_incident_for_report(report_id)
            if existing is not None:
                return existing
            try:
                incident_id = self._pipeline.place_report(session, report_id, None).incident_id
                session.commit()
            except IntegrityError as err:
                session.rollback()
                if not _lost_race(err):
                    raise
                logger.info("Report %s was placed by a concurrent run", report_id)
                return incidents.active_incident_for_report(report_id)
        return incident_id

    # Graph nodes. Each takes the state and returns the keys it changes.

    def load_report(self, state: ExtractionState) -> dict[str, Any]:
        report_id = state["report_id"]
        with self._session_factory() as session:
            report = ExtractionRepository(session).load_report(report_id)
            if report is None:
                return _finished(
                    ExtractionOutcome.FAILED,
                    error_code=ExtractionErrorCode.REPORT_NOT_FOUND,
                    error_message=f"report {report_id} does not exist",
                )
            if report.deleted:
                return _finished(ExtractionOutcome.SKIPPED_DELETED)
            placed = IncidentRepository(session).active_incident_for_report(report_id)
            done = ExtractionRepository(session).succeeded_for_report(
                report_id, self._settings.prompt_version, self._settings.embedding_model
            )
        if placed is not None and done is not None:
            return _finished(
                ExtractionOutcome.ALREADY_DONE, extraction_id=done.id, incident_id=placed
            )
        return {"report": report}

    def check_cache(self, state: ExtractionState) -> dict[str, Any]:
        report = state["report"]
        version, embedding_model = self._settings.prompt_version, self._settings.embedding_model
        with self._session_factory() as session:
            repo = ExtractionRepository(session)
            cached = repo.succeeded_for_report(
                report.report_id, version, embedding_model
            ) or repo.succeeded_for_content(report.content_hash, version, embedding_model)
        if cached is not None:
            return {"cache_hit": True, "cached": cached}
        if self._settings.extraction_mode is ExtractionMode.REPLAY:
            if self._replay_cache is not None:
                recorded = self._replay_cache.lookup(report.content_hash)
                if recorded is not None:
                    return {"cache_hit": True, "recorded": recorded}
            return self._failure(
                state,
                ExtractionErrorCode.REPLAY_CACHE_MISS,
                f"no cached extraction for content_hash {report.content_hash} "
                f"(prompt {version}, embeddings {embedding_model})",
            )
        return {}

    def copy_cached(self, state: ExtractionState) -> dict[str, Any]:
        # Nothing to fetch: persist_and_place writes the copy (or reuses the report's own
        # row) inside its transaction, from `cached` or `recorded`.
        return {}

    def build_prompt(self, state: ExtractionState) -> dict[str, Any]:
        try:
            report_input = self._inputs.load(state["report"])
        except PhotoUnreadable as err:
            return self._failure(state, ExtractionErrorCode.PHOTO_UNREADABLE, str(err))
        return {"report_input": report_input, "request": render(self._prompt, report_input)}

    def call_model(self, state: ExtractionState) -> dict[str, Any]:
        report_id = state["report_id"]
        with self._session_factory() as session:
            saved = ExtractionRepository(session).saved_generation(
                report_id, self._settings.prompt_version
            )
        if saved is not None:
            # An earlier run paid for this answer and only its embedding was stopped.
            logger.info("Report %s: reusing the answer saved by an earlier run", report_id)
            return {
                "attempt_result": ExtractionAttempt(
                    output=saved.output,
                    model=saved.model,
                    gemini_calls=0,
                    latency_ms=saved.latency_ms or 0,
                    repaired=False,
                )
            }
        try:
            return {"attempt_result": self._extractor.extract(state["request"])}
        except ExtractionFailed as failure:
            return {"failed": True, "failure": failure}
        except ExtractionDeferred as deferred:
            return self._defer(state, deferred)

    def embed(self, state: ExtractionState) -> dict[str, Any]:
        attempt = state["attempt_result"]
        report_input = state["report_input"]
        text = "\n".join(
            part
            for part in (attempt.output.summary, report_input.text, report_input.transcript)
            if part
        )
        raw_output: dict[str, Any] | None = None
        try:
            routed = self._embedder.embed(text)
        except ExtractionDeferred as stopped:
            deferred = stopped.after(attempt.gemini_calls, model=attempt.model)
            raw_output = saved_generation_raw_output(
                attempt.output, embedding_rate_limited=deferred.embedding_rate_limited
            )
            if not (deferred.embedding_rate_limited and self._embedding_deferrals_spent(state)):
                return self._defer(state, deferred, raw_output=raw_output)
            # Gemini keeps refusing embeddings: spend the attempt so the job can end.
            code = ExtractionErrorCode.EMBEDDING_FAILED
            message = (
                f"Gemini rate-limited the embedding again after "
                f"{self._settings.embedding_max_deferrals} deferrals ({deferred})"
            )
            calls = deferred.gemini_calls
        except EmbeddingCallFailed as err:
            code, message = err.cause.code, err.cause.message
            calls = attempt.gemini_calls + err.gemini_calls
        else:
            calls = attempt.gemini_calls + routed.gemini_calls
            if len(routed.vector) == EMBEDDING_DIMENSIONS:
                return {"embedding": routed.vector, "embedding_calls": routed.gemini_calls}
            code = ExtractionErrorCode.EMBEDDING_DIMENSION_MISMATCH
            message = f"{self._embedder.model_name} returned {len(routed.vector)} dimensions"
        return {
            "failed": True,
            "failure": ExtractionFailed(
                code,
                message,
                model=attempt.model,
                gemini_calls=calls,
                latency_ms=self._elapsed_ms(state),
                raw_output=raw_output,
            ),
        }

    def persist_and_place(self, state: ExtractionState) -> dict[str, Any]:
        if state["lease_lost"].is_set():
            return _finished(ExtractionOutcome.LEASE_LOST)
        report_id = state["report_id"]
        with self._session_factory() as session:
            try:
                extraction_id = self._insert_succeeded(session, state)
                placement = self._pipeline.place_report(session, report_id, extraction_id)
                if self._called_gemini(state):
                    # Gemini answered, so its quota is back: end any pause in the same commit.
                    ExtractionPauseRepository(session).clear()
                session.commit()
            except IntegrityError as err:
                session.rollback()
                if not _lost_race(err):
                    raise
                # Another run of this report committed first (unique succeeded extraction or
                # unique active link). Its result stands; this run writes nothing.
                logger.info("Report %s was extracted by a concurrent run", report_id)
                return _finished(ExtractionOutcome.ALREADY_DONE)
        return _finished(
            ExtractionOutcome.SUCCEEDED,
            extraction_id=extraction_id,
            incident_id=placement.incident_id,
        )

    def fail_attempt(self, state: ExtractionState) -> dict[str, Any]:
        if state["lease_lost"].is_set():
            return _finished(ExtractionOutcome.LEASE_LOST)
        failure = state["failure"]
        report_id = state["report_id"]
        final = state["attempt"] >= state["max_attempts"] or failure.code in JOB_ENDING_ERROR_CODES
        incident_id = None
        with self._session_factory() as session:
            try:
                ExtractionRepository(session).insert_failed(
                    NewFailedExtraction(
                        report_id=report_id,
                        model=failure.model,
                        prompt_version=self._settings.prompt_version,
                        error=f"{failure.code}: {failure.message}",
                        latency_ms=failure.latency_ms,
                        gemini_calls=failure.gemini_calls,
                        raw_output=failure.raw_output,
                    )
                )
                if final:
                    # The last attempt places the report unclassified, so it never vanishes
                    # from the dispatcher's view.
                    incident_id = self._pipeline.place_report(session, report_id, None).incident_id
                session.commit()
            except IntegrityError as err:
                session.rollback()
                if not _lost_race(err):
                    raise
                logger.info("Report %s was placed by a concurrent run", report_id)
                return _finished(ExtractionOutcome.ALREADY_DONE)
        return _finished(ExtractionOutcome.FAILED, incident_id=incident_id)

    # Helpers.

    def _embedding_deferrals_spent(self, state: ExtractionState) -> bool:
        with self._session_factory() as session:
            deferrals = ExtractionRepository(session).embedding_rate_limit_deferrals(
                state["report_id"], self._settings.prompt_version
            )
        return deferrals >= self._settings.embedding_max_deferrals

    def _defer(
        self,
        state: ExtractionState,
        deferred: ExtractionDeferred,
        *,
        raw_output: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Gemini can't take the call: pause extraction and postpone the job; the handler
        refunds the attempt. Calls already made are recorded in a failed row, in the same
        transaction, because the budget is counted from `report_extractions`."""
        if state["lease_lost"].is_set():
            return _finished(ExtractionOutcome.LEASE_LOST)
        with self._session_factory() as session:
            if deferred.gemini_calls > 0:
                ExtractionRepository(session).insert_failed(
                    NewFailedExtraction(
                        report_id=state["report_id"],
                        model=deferred.model or NO_MODEL,
                        prompt_version=self._settings.prompt_version,
                        error=f"{ExtractionErrorCode.DEFERRED}: {deferred}",
                        latency_ms=self._elapsed_ms(state),
                        gemini_calls=deferred.gemini_calls,
                        raw_output=raw_output,
                    )
                )
            ExtractionPauseRepository(session).set_paused(deferred.reason, deferred.resumes_at)
            session.commit()
        logger.warning(
            "Report %s: Gemini budget reached (%s); extraction paused until %s",
            state["report_id"],
            deferred.reason,
            deferred.resumes_at.isoformat(),
        )
        return _finished(
            ExtractionOutcome.DEFERRED,
            deferred_until=deferred.resumes_at,
            pause_reason=deferred.reason,
        )

    @staticmethod
    def _called_gemini(state: ExtractionState) -> bool:
        attempt = state.get("attempt_result")
        if state.get("cached") is not None or attempt is None:
            return False
        # A reused answer costs no generation, but its embedding still reached Gemini.
        return attempt.gemini_calls + state.get("embedding_calls", 0) > 0

    def _insert_succeeded(self, session: Session, state: ExtractionState) -> uuid.UUID:
        repo = ExtractionRepository(session)
        report_id = state["report_id"]
        cached = state.get("cached")
        if cached is not None:
            if cached.report_id == report_id:
                return cached.id
            return repo.insert_succeeded(
                NewSucceededExtraction(
                    report_id=report_id,
                    model=cached.model,
                    prompt_version=cached.prompt_version,
                    output=cached.output,
                    embedding=cached.embedding,
                    embedding_model=cached.embedding_model,
                    latency_ms=cached.latency_ms,
                    gemini_calls=0,
                    source_extraction_id=cached.root_id,
                )
            )
        recorded = state.get("recorded")
        if recorded is not None:
            return repo.insert_succeeded(self._recorded_extraction(report_id, recorded))
        attempt = state["attempt_result"]
        return repo.insert_succeeded(
            NewSucceededExtraction(
                report_id=report_id,
                model=attempt.model,
                prompt_version=self._settings.prompt_version,
                output=attempt.output,
                embedding=state["embedding"],
                embedding_model=self._embedder.model_name,
                latency_ms=attempt.latency_ms,
                gemini_calls=attempt.gemini_calls + state.get("embedding_calls", 0),
            )
        )

    def _recorded_extraction(
        self, report_id: uuid.UUID, recorded: CacheLine
    ) -> NewSucceededExtraction:
        """A JSONL hit becomes an original row (no source), as the recorded model wrote it."""
        return NewSucceededExtraction(
            report_id=report_id,
            model=recorded.model,
            prompt_version=self._settings.prompt_version,
            output=recorded.output,
            embedding=list(recorded.embedding),
            embedding_model=recorded.embedding_model,
            latency_ms=recorded.latency_ms,
            gemini_calls=0,
            source_extraction_id=None,
        )

    def _failure(
        self, state: ExtractionState, code: ExtractionErrorCode, message: str
    ) -> dict[str, Any]:
        """A failure before any model call: no model, no Gemini calls."""
        return {
            "failed": True,
            "failure": ExtractionFailed(
                code, message, model=NO_MODEL, gemini_calls=0, latency_ms=self._elapsed_ms(state)
            ),
        }

    @staticmethod
    def _elapsed_ms(state: ExtractionState) -> int:
        return round((time.monotonic() - state["started_at"]) * 1000)
