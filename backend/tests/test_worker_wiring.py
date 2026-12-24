import gc
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy.orm import Session, sessionmaker

from app.config import MediaStoreKind, Settings, WorkerSettingsError
from app.domain.enums import EmbeddingProvider, ExtractionMode
from app.extraction.providers.gemini import GeminiEmbedder, GeminiVisionModel
from app.managers.incident_pipeline import DefaultIncidentPipeline
from app.managers.merge_manager import SpatialMergeManager
from app.managers.priority_manager import DefaultPriorityManager
from app.media.local import LocalMediaStore
from app.priority.rules import DEFAULT_RULES_PATH
from app.worker import main as worker_main
from app.worker import wiring
from app.worker.main import Worker
from tests.merge.helpers import add_report, incident_row


def _settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)


def test_replay_builds_no_model_client_and_needs_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_client(**kwargs: object) -> None:
        raise AssertionError("replay mode must not build a Gemini client")

    monkeypatch.setattr(wiring, "make_client", no_client)

    providers = wiring.build_providers(_settings(extraction_mode=ExtractionMode.REPLAY))

    assert isinstance(providers.vision, wiring.ReplayOnlyVisionModel)
    assert providers.embedder.model_name == "gemini-embedding-001"


def test_live_mode_builds_the_gemini_adapters() -> None:
    providers = wiring.build_providers(_settings(gemini_api_key="k"))

    assert isinstance(providers.vision, GeminiVisionModel)
    assert providers.vision.model_name == "gemini-3.5-flash-lite"
    assert isinstance(providers.embedder, GeminiEmbedder)
    assert providers.embedder.model_name == "gemini-embedding-001"


def test_live_mode_keeps_the_gemini_client_open() -> None:
    # The adapters hold only client.models; if nothing holds the client, garbage collection
    # closes its HTTP connection and every model call fails with "client has been closed".
    # Keep only the adapters, as the worker does once it is built.
    providers = wiring.build_providers(_settings(gemini_api_key="k"))
    vision, embedder = providers.vision, providers.embedder
    del providers
    gc.collect()

    for adapter in (vision, embedder):
        assert isinstance(adapter, GeminiVisionModel | GeminiEmbedder)
        http = adapter._models._api_client._httpx_client  # type: ignore[attr-defined]
        assert not http.is_closed


def test_live_mode_without_a_key_fails_clearly() -> None:
    with pytest.raises(WorkerSettingsError, match="GEMINI_API_KEY"):
        wiring.build_providers(_settings(extraction_mode=ExtractionMode.LIVE))


def test_ollama_embeddings_fail_until_week_2() -> None:
    with pytest.raises(WorkerSettingsError, match="EMBEDDING_PROVIDER"):
        wiring.build_providers(
            _settings(gemini_api_key="k", embedding_provider=EmbeddingProvider.OLLAMA)
        )


def test_local_media_store_by_default() -> None:
    assert isinstance(wiring.build_media_store(_settings()), LocalMediaStore)


def test_supabase_media_store_is_not_readable_yet() -> None:
    settings = _settings(
        media_store=MediaStoreKind.SUPABASE,
        supabase_url="https://example.supabase.co",
        supabase_service_key="k",
        supabase_bucket="b",
    )

    with pytest.raises(WorkerSettingsError, match="supabase"):
        wiring.build_media_store(settings)


def test_pipeline_uses_the_spatial_merge_manager_with_configured_thresholds() -> None:
    pipeline = wiring.build_pipeline(_settings(merge_max_distance_m=99, merge_min_similarity=0.8))

    assert isinstance(pipeline, DefaultIncidentPipeline)
    assert isinstance(pipeline.merge, SpatialMergeManager)
    assert pipeline.merge.thresholds.max_distance_m == 99
    assert pipeline.merge.thresholds.min_similarity == 0.8


def test_build_worker_in_replay_mode(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    worker = wiring.build_worker(
        _settings(extraction_mode=ExtractionMode.REPLAY, replay_cache_dir=tmp_path),
        session_factory=session_factory,
    )

    try:
        assert isinstance(worker, Worker)
        assert worker.run_once() == 0
    finally:
        worker.close()


def test_pipeline_ranks_placed_incidents_with_the_rules(session: Session) -> None:
    pipeline = wiring.build_pipeline(_settings())
    added = add_report(session, damage_type="flooding")

    result = pipeline.place_report(session, added.report_id, added.extraction_id)

    incident = incident_row(session, result.incident_id)
    # Flooding 15, road blocked 25, high severity 15 (the fake extraction).
    assert incident.priority == 55
    assert [r["code"] for r in incident.priority_reasons] == [
        "ROAD_BLOCKED",
        "SEVERITY_HIGH",
        "TYPE_FLOODING",
        "SINGLE_REPORT",
    ]


def test_priority_manager_uses_the_configured_rules(tmp_path: Path) -> None:
    data = yaml.safe_load(DEFAULT_RULES_PATH.read_text())
    data["version"] = "v7"
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(data))

    manager = wiring.build_priority_manager(_settings(priority_rules_path=path))

    assert isinstance(manager, DefaultPriorityManager)
    assert manager.rules_version == "v7"


def test_bad_rules_stop_the_pipeline(tmp_path: Path) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(
        yaml.safe_dump({**yaml.safe_load(DEFAULT_RULES_PATH.read_text()), "max_score": 150})
    )

    with pytest.raises(WorkerSettingsError, match="max_score"):
        wiring.build_pipeline(_settings(priority_rules_path=path))


def test_bad_rules_exit_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text("version: v1\ncolour: red\n")
    settings = _settings(extraction_mode=ExtractionMode.REPLAY, priority_rules_path=path)
    monkeypatch.setattr(worker_main, "get_settings", lambda: settings)

    def started(worker: Worker) -> None:
        worker.close()
        raise AssertionError("the worker started with an invalid rules file")

    monkeypatch.setattr(worker_main, "install_signal_handlers", started)

    with pytest.raises(SystemExit) as exited:
        worker_main.main()

    assert exited.value.code == worker_main.EXIT_SETTINGS_ERROR == 2
