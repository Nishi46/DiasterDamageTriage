"""The extraction graph (Feature 3 spec, "Graph"), wired with LangGraph.

    load_report → check_cache ─hit──→ copy_cached ───────────────────→ persist_and_place
                       │ miss
                       ▼
                 build_prompt → call_model (validate, repair once) → embed → persist_and_place

Any node may end the run (`finished`: an early exit, a deferral or the final placement) or
send it to `fail_attempt` (`failed`: a replay miss, an unreadable photo, invalid output, an
embedding failure). Nodes are injected, so routing is tested without a database or a
model; `ExtractionManager` supplies the real ones.
"""

import threading
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any, Final, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.domain.enums import ExtractionErrorCode, ExtractionPauseReason
from app.domain.extraction_records import StoredExtraction, StoredReport
from app.extraction.inputs import ReportInput
from app.extraction.providers.base import ModelRequest
from app.extraction.replay_cache import CacheLine
from app.extraction.structured import ExtractionAttempt, ExtractionFailed

LOAD_REPORT: Final = "load_report"
CHECK_CACHE: Final = "check_cache"
COPY_CACHED: Final = "copy_cached"
BUILD_PROMPT: Final = "build_prompt"
CALL_MODEL: Final = "call_model"
EMBED: Final = "embed"
PERSIST_AND_PLACE: Final = "persist_and_place"
FAIL_ATTEMPT: Final = "fail_attempt"
NODE_NAMES: Final = (
    LOAD_REPORT,
    CHECK_CACHE,
    COPY_CACHED,
    BUILD_PROMPT,
    CALL_MODEL,
    EMBED,
    PERSIST_AND_PLACE,
    FAIL_ATTEMPT,
)


class ExtractionState(TypedDict, total=False):
    # Set by the caller.
    report_id: uuid.UUID
    attempt: int
    max_attempts: int
    lease_lost: threading.Event
    started_at: float  # time.monotonic() when the run began, for latency_ms
    # Routing flags.
    finished: bool
    failed: bool
    cache_hit: bool
    # Data passed between nodes.
    report: StoredReport
    cached: StoredExtraction
    recorded: CacheLine  # a JSONL replay hit (replay mode only)
    report_input: ReportInput
    request: ModelRequest
    attempt_result: ExtractionAttempt
    embedding: list[float]
    embedding_calls: int  # Gemini calls the embedding cost, added to the succeeded row
    failure: ExtractionFailed
    # The outcome, filled in by whichever node ends the run.
    outcome: str
    extraction_id: uuid.UUID
    incident_id: uuid.UUID
    deferred_until: datetime
    pause_reason: ExtractionPauseReason
    error_code: ExtractionErrorCode  # failures that write no row (REPORT_NOT_FOUND)
    error_message: str


Node = Callable[[ExtractionState], dict[str, Any]]


class ExtractionNodes(Protocol):
    def load_report(self, state: ExtractionState) -> dict[str, Any]: ...
    def check_cache(self, state: ExtractionState) -> dict[str, Any]: ...
    def copy_cached(self, state: ExtractionState) -> dict[str, Any]: ...
    def build_prompt(self, state: ExtractionState) -> dict[str, Any]: ...
    def call_model(self, state: ExtractionState) -> dict[str, Any]: ...
    def embed(self, state: ExtractionState) -> dict[str, Any]: ...
    def persist_and_place(self, state: ExtractionState) -> dict[str, Any]: ...
    def fail_attempt(self, state: ExtractionState) -> dict[str, Any]: ...


def _then(next_node: str) -> Callable[[ExtractionState], str]:
    def route(state: ExtractionState) -> str:
        if state.get("finished"):
            return END
        if state.get("failed"):
            return FAIL_ATTEMPT
        return next_node

    return route


def _after_check_cache(state: ExtractionState) -> str:
    if state.get("cache_hit"):
        return COPY_CACHED
    return _then(BUILD_PROMPT)(state)


ExtractionGraph = CompiledStateGraph[ExtractionState, None, ExtractionState, ExtractionState]


def build_graph(nodes: ExtractionNodes) -> ExtractionGraph:
    graph = StateGraph(ExtractionState)
    for name in NODE_NAMES:
        graph.add_node(name, getattr(nodes, name))

    graph.add_edge(START, LOAD_REPORT)
    graph.add_conditional_edges(LOAD_REPORT, _then(CHECK_CACHE), [END, FAIL_ATTEMPT, CHECK_CACHE])
    graph.add_conditional_edges(
        CHECK_CACHE, _after_check_cache, [END, FAIL_ATTEMPT, COPY_CACHED, BUILD_PROMPT]
    )
    graph.add_conditional_edges(
        COPY_CACHED, _then(PERSIST_AND_PLACE), [END, FAIL_ATTEMPT, PERSIST_AND_PLACE]
    )
    graph.add_conditional_edges(BUILD_PROMPT, _then(CALL_MODEL), [END, FAIL_ATTEMPT, CALL_MODEL])
    graph.add_conditional_edges(CALL_MODEL, _then(EMBED), [END, FAIL_ATTEMPT, EMBED])
    graph.add_conditional_edges(
        EMBED, _then(PERSIST_AND_PLACE), [END, FAIL_ATTEMPT, PERSIST_AND_PLACE]
    )
    graph.add_edge(PERSIST_AND_PLACE, END)
    graph.add_edge(FAIL_ATTEMPT, END)
    return graph.compile()
