"""Routing only: stub nodes record the order they run in. No database, no models."""

import uuid
from collections.abc import Callable
from typing import Any

from app.extraction.graph import NODE_NAMES, ExtractionState, build_graph

Update = dict[str, Any]


class RecordingNodes:
    """Each node records its name and returns the update scripted for it (default: {})."""

    def __init__(self, updates: dict[str, Update] | None = None) -> None:
        self.visited: list[str] = []
        self._updates = updates or {}

    def node(self, name: str) -> Callable[[ExtractionState], Update]:
        def run(state: ExtractionState) -> Update:
            self.visited.append(name)
            return self._updates.get(name, {})

        return run

    def __getattr__(self, name: str) -> Callable[[ExtractionState], Update]:
        if name in NODE_NAMES:
            return self.node(name)
        raise AttributeError(name)


def _run(updates: dict[str, Update]) -> list[str]:
    nodes = RecordingNodes(updates)
    graph = build_graph(nodes)
    graph.invoke({"report_id": uuid.uuid4(), "attempt": 1, "max_attempts": 5})
    return nodes.visited


FINISHED = {"finished": True}
FAILED = {"failed": True}


def test_live_miss_runs_the_model_path() -> None:
    assert _run({"persist_and_place": FINISHED}) == [
        "load_report",
        "check_cache",
        "build_prompt",
        "call_model",
        "embed",
        "persist_and_place",
    ]


def test_cache_hit_skips_the_model() -> None:
    assert _run({"check_cache": {"cache_hit": True}}) == [
        "load_report",
        "check_cache",
        "copy_cached",
        "persist_and_place",
    ]


def test_replay_miss_skips_model() -> None:
    assert _run({"check_cache": FAILED}) == ["load_report", "check_cache", "fail_attempt"]


def test_unreadable_photo_fails_before_the_model() -> None:
    assert _run({"build_prompt": FAILED}) == [
        "load_report",
        "check_cache",
        "build_prompt",
        "fail_attempt",
    ]


def test_invalid_output_fails() -> None:
    assert _run({"call_model": FAILED}) == [
        "load_report",
        "check_cache",
        "build_prompt",
        "call_model",
        "fail_attempt",
    ]


def test_embedding_failure_fails() -> None:
    assert _run({"embed": FAILED})[-2:] == ["embed", "fail_attempt"]


def test_deferred_ends_without_fail_attempt() -> None:
    assert _run({"call_model": FINISHED}) == [
        "load_report",
        "check_cache",
        "build_prompt",
        "call_model",
    ]


def test_early_exit_from_load_report() -> None:
    assert _run({"load_report": FINISHED}) == ["load_report"]


def test_load_report_failure_goes_to_fail_attempt() -> None:
    assert _run({"load_report": FAILED}) == ["load_report", "fail_attempt"]


def test_state_updates_reach_later_nodes() -> None:
    seen: dict[str, Any] = {}

    class Nodes(RecordingNodes):
        def persist_and_place(self, state: ExtractionState) -> Update:
            seen.update(state)
            return FINISHED

    nodes = Nodes({"embed": {"embedding": [0.5]}})
    build_graph(nodes).invoke({"report_id": uuid.uuid4(), "attempt": 2, "max_attempts": 5})

    assert seen["embedding"] == [0.5]
    assert seen["attempt"] == 2
