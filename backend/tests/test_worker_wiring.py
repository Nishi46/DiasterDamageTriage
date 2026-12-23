import gc
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.config import MediaStoreKind, Settings, WorkerSettingsError
from app.domain.enums import EmbeddingProvider, ExtractionMode
from app.extraction.providers.gemini import GeminiEmbedder, GeminiVisionModel
from app.managers.incident_pipeline import DefaultIncidentPipeline
from app.media.local import LocalMediaStore
from app.worker import wiring
from app.worker.main import Worker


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


def test_placeholder_pipeline_is_wired_by_default() -> None:
    assert isinstance(wiring.build_pipeline(), DefaultIncidentPipeline)


def test_build_worker_in_replay_mode(session_factory: sessionmaker[Session]) -> None:
    worker = wiring.build_worker(
        _settings(extraction_mode=ExtractionMode.REPLAY), session_factory=session_factory
    )

    try:
        assert isinstance(worker, Worker)
        assert worker.run_once() == 0
    finally:
        worker.close()
