"""The eval harness: in-process intake plus the replay worker, one report at a time."""

import uuid
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.maintenance import truncate_all
from app.domain.enums import ExtractionMode, JobStatus, LocationSource
from app.evals.dataset import DatasetReport, HardCase
from app.evals.harness import RECEIVED_BASE, EvalHarness, FinalState, precheck, received_at
from app.evals.validate import report_content_hash
from app.extraction.replay_cache import ReplayCache
from app.models.incidents import Incident
from app.models.reports import Report
from tests.evals.cache_helpers import write_cache
from tests.evals.helpers import BuiltDataset, build_dataset


def _distinct_texts(built: BuiltDataset) -> None:
    """Gives every report its own text, so no two share a content hash (and an answer)."""
    built.rewrite(
        reports=[
            r if r.text is None else r.model_copy(update={"text": f"{r.text} ({r.eval_id})"})
            for r in built.reports
        ]
    )


@pytest.fixture
def dataset(tmp_path: Path) -> BuiltDataset:
    built = build_dataset(tmp_path / "dataset")
    _distinct_texts(built)
    return built


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    fields: dict[str, Any] = {"replay_cache_dir": tmp_path / "cache", "intake_passcode": None}
    fields.update(overrides)
    return Settings(_env_file=None, **fields)


@pytest.fixture
def settings(tmp_path: Path, dataset: BuiltDataset) -> Settings:
    settings = _settings(tmp_path)
    write_cache(dataset.root, dataset.reports, settings)
    return settings


@pytest.fixture
def harnesses() -> Iterator[list[EvalHarness]]:
    made: list[EvalHarness] = []
    yield made
    for harness in made:
        harness.close()


def _harness(
    settings: Settings,
    session_factory: sessionmaker[Session],
    dataset: BuiltDataset,
    tmp_path: Path,
    harnesses: list[EvalHarness],
) -> EvalHarness:
    harness = EvalHarness.for_replay(
        settings,
        session_factory,
        dataset_dir=dataset.root,
        media_dir=tmp_path / f"media-{len(harnesses)}",
    )
    harnesses.append(harness)
    return harness


def _groups(state: FinalState) -> set[frozenset[str]]:
    by_incident: dict[uuid.UUID | None, set[str]] = {}
    for result in state.reports:
        by_incident.setdefault(result.state.incident_id, set()).add(result.item.eval_id)
    return {frozenset(ids) for ids in by_incident.values()}


def _group_of(state: FinalState, eval_id: str) -> set[str]:
    return next(set(group) for group in _groups(state) if eval_id in group)


def _ranked_eval_ids(state: FinalState) -> list[list[str]]:
    members: dict[uuid.UUID, list[str]] = {}
    for result in state.reports:
        if result.state.incident_id is not None:
            members.setdefault(result.state.incident_id, []).append(result.item.eval_id)
    return [sorted(members.get(incident_id, [])) for incident_id in state.ranked()]


def test_replay_forms_the_expected_incidents(
    settings: Settings,
    session_factory: sessionmaker[Session],
    dataset: BuiltDataset,
    tmp_path: Path,
    harnesses: list[EvalHarness],
) -> None:
    harness = _harness(settings, session_factory, dataset, tmp_path, harnesses)

    state = harness.run(dataset.reports)

    # The three reports of one fallen tree merge.
    assert _group_of(state, "r001") == {"r001", "r002", "r003"}
    # The second tree 110 m away (near_but_separate) stays apart.
    assert _group_of(state, "r004") == {"r004"}
    assert all(result.state.incident_id is not None for result in state.reports)
    assert state.cap_hits == 0


def test_replay_makes_no_provider_calls(
    settings: Settings,
    session_factory: sessionmaker[Session],
    dataset: BuiltDataset,
    tmp_path: Path,
    harnesses: list[EvalHarness],
) -> None:
    # The replay-only providers raise when called, so a call would leave a report with no
    # extraction and a failed attempt.
    harness = _harness(settings, session_factory, dataset, tmp_path, harnesses)

    state = harness.run(dataset.reports)

    assert all(result.state.extraction is not None for result in state.reports)
    assert state.failed_attempts == {}
    assert state.job_counts[JobStatus.FAILED] == 0
    assert state.job_counts[JobStatus.DONE] == len(dataset.reports)


def test_received_at_is_the_base_plus_offset_plus_index_ms(
    settings: Settings,
    session_factory: sessionmaker[Session],
    dataset: BuiltDataset,
    tmp_path: Path,
    harnesses: list[EvalHarness],
) -> None:
    harness = _harness(settings, session_factory, dataset, tmp_path, harnesses)

    state = harness.run(dataset.reports)

    ordered = sorted(dataset.reports, key=lambda r: (r.submitted_offset_s, r.eval_id))
    for index, item in enumerate(ordered):
        expected = RECEIVED_BASE + timedelta(seconds=item.submitted_offset_s, milliseconds=index)
        assert received_at(item, index) == expected
        assert state.by_eval_id(item.eval_id).state.received_at == expected


def _time_window_reports(built: BuiltDataset, gap_h: int) -> list[DatasetReport]:
    """The two flooded nights at one spot, both by GPS, `gap_h` hours apart."""
    nights = [r for r in built.reports if r.label.hard_case is HardCase.TIME_WINDOW]
    first, second = sorted(nights, key=lambda r: r.submitted_offset_s)
    point = {"lat": first.lat, "lon": first.lon, "accuracy_m": 10.0}
    return [
        first.model_copy(update={"location_source": LocationSource.GPS, **point}),
        second.model_copy(
            update={
                "location_source": LocationSource.GPS,
                "submitted_offset_s": first.submitted_offset_s + gap_h * 3600,
                **point,
            }
        ),
    ]


@pytest.mark.parametrize(("window_h", "merged"), [(12, False), (24, True)])
def test_time_window_pair_stays_separate(
    tmp_path: Path,
    session_factory: sessionmaker[Session],
    dataset: BuiltDataset,
    harnesses: list[EvalHarness],
    window_h: int,
    merged: bool,
) -> None:
    pair = _time_window_reports(dataset, gap_h=20)
    dataset.rewrite(reports=pair)
    settings = _settings(tmp_path, merge_time_window_h=window_h)
    # Same answer and vector for both, so only the 20 h gap can keep them apart (R3).
    write_cache(dataset.root, pair, settings, group=lambda r: "underpass")
    harness = _harness(settings, session_factory, dataset, tmp_path, harnesses)

    state = harness.run(pair)

    assert (len(_groups(state)) == 1) is merged


def test_five_runs_same_groupings_and_order(
    settings: Settings,
    session_factory: sessionmaker[Session],
    db_engine: Engine,
    dataset: BuiltDataset,
    tmp_path: Path,
    harnesses: list[EvalHarness],
) -> None:
    runs = []
    for _ in range(5):
        truncate_all(db_engine)
        harness = _harness(settings, session_factory, dataset, tmp_path, harnesses)
        state = harness.run(dataset.reports)
        runs.append((_groups(state), _ranked_eval_ids(state)))

    assert all(run == runs[0] for run in runs)


def test_a_shuffled_order_keeps_each_reports_received_at(
    settings: Settings,
    session_factory: sessionmaker[Session],
    dataset: BuiltDataset,
    tmp_path: Path,
    harnesses: list[EvalHarness],
) -> None:
    harness = _harness(settings, session_factory, dataset, tmp_path, harnesses)
    canonical = harness.canonical_order(dataset.reports)

    state = harness.run(dataset.reports, order=list(reversed(canonical)))

    for index, item in enumerate(canonical):
        assert state.by_eval_id(item.eval_id).state.received_at == received_at(item, index)


def test_precheck_lists_missing_hashes_and_submits_nothing(
    tmp_path: Path,
    session: Session,
    dataset: BuiltDataset,
) -> None:
    settings = _settings(tmp_path)
    write_cache(dataset.root, dataset.reports, settings, leave_out={"r004"})
    cache = ReplayCache.load(
        settings.replay_cache_dir,
        prompt_version=settings.prompt_version,
        model=settings.replay_model,
        embedding_model=settings.embedding_model,
    )
    r004 = next(r for r in dataset.reports if r.eval_id == "r004")

    misses = precheck(dataset.root, dataset.reports, cache, frozenset())

    assert [(m.eval_id, m.content_hash) for m in misses] == [
        ("r004", report_content_hash(dataset.root, r004))
    ]
    assert session.scalar(select(func.count()).select_from(Report)) == 0
    # A recorded failure covers the item.
    assert precheck(dataset.root, dataset.reports, cache, frozenset({misses[0].content_hash})) == []


def test_recorded_failure_counts_as_model_failure_not_unexpected(
    tmp_path: Path,
    session_factory: sessionmaker[Session],
    dataset: BuiltDataset,
    harnesses: list[EvalHarness],
) -> None:
    settings = _settings(tmp_path)
    write_cache(dataset.root, dataset.reports, settings, leave_out={"r004"})
    r004 = next(r for r in dataset.reports if r.eval_id == "r004")
    recorded = frozenset({report_content_hash(dataset.root, r004)})
    harness = _harness(settings, session_factory, dataset, tmp_path, harnesses)

    state = harness.run(dataset.reports)

    result = state.by_eval_id("r004")
    assert result.state.extraction is None
    assert result.state.incident_id is not None
    with session_factory() as session:
        assert session.get(Incident, result.state.incident_id).damage_type is None  # type: ignore[union-attr]
    split = state.failure_split(recorded)
    assert (split.recorded, split.unexpected) == (1, 0)
    assert state.failure_split(frozenset()).unexpected == 1


def test_cap_warning_is_counted(
    tmp_path: Path,
    session_factory: sessionmaker[Session],
    dataset: BuiltDataset,
    harnesses: list[EvalHarness],
) -> None:
    settings = _settings(tmp_path, merge_max_candidates=1)
    write_cache(dataset.root, dataset.reports, settings)
    harness = _harness(settings, session_factory, dataset, tmp_path, harnesses)

    state = harness.run(dataset.reports)

    assert state.cap_hits > 0


def test_for_replay_scrubs_the_key_and_runs_one_job_at_a_time(
    tmp_path: Path,
    session_factory: sessionmaker[Session],
    dataset: BuiltDataset,
    harnesses: list[EvalHarness],
) -> None:
    base = _settings(tmp_path, gemini_api_key="real-key", worker_concurrency=4)
    write_cache(dataset.root, dataset.reports, base)
    harness = _harness(base, session_factory, dataset, tmp_path, harnesses)

    assert harness.settings.extraction_mode is ExtractionMode.REPLAY
    assert harness.settings.gemini_api_key is None
    assert harness.settings.worker_concurrency == 1
    token = harness.settings.simulator_token
    assert token is not None and token.get_secret_value()
    assert harness.settings.media_local_dir == tmp_path / "media-0"
