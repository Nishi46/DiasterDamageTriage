from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.deps import build_stream_hub
from app.api.errors import install_error_handlers
from app.api.routers import auth, health, incidents, reports, stream
from app.api.routers import config as config_router
from app.config import MediaStoreKind, Settings, get_settings
from app.db.session import get_session_factory
from app.priority.rules import load_rules
from app.stream.hub import StreamHub
from app.stream.shutdown import close_on_exit_signals

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None, *, stream_hub: StreamHub | None = None) -> FastAPI:
    """`stream_hub` lets tests supply a hub on their own database; the app builds one."""
    resolved = settings or get_settings()
    # An invalid rules file raises here, so the api never starts with half a rule set.
    rules = load_rules(resolved.priority_rules_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        hub = stream_hub or build_stream_hub(resolved, get_session_factory())
        app.state.stream_hub = hub
        remove_signal_hook = close_on_exit_signals(hub)
        try:
            yield
        finally:
            remove_signal_hook()
            await hub.aclose()

    app = FastAPI(title="Disaster damage triage", lifespan=lifespan)
    app.state.priority_rules = rules
    install_error_handlers(app)
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(incidents.router, prefix=API_PREFIX)
    app.include_router(config_router.router, prefix=API_PREFIX)
    app.include_router(reports.router, prefix=API_PREFIX)
    app.include_router(stream.router, prefix=API_PREFIX)
    _mount_local_media(app, resolved)
    return app


def _mount_local_media(app: FastAPI, settings: Settings) -> None:
    """Serve LocalMediaStore files in development. Supabase serves its own URLs."""
    base = settings.media_public_base_url.rstrip("/")
    if settings.media_store is not MediaStoreKind.LOCAL or not base.startswith("/"):
        return
    app.mount(base, _MediaFiles(directory=settings.media_local_dir, check_dir=False), name="media")


class _MediaFiles(StaticFiles):
    """The media folder appears with the first stored photo; until then every path is a 404."""

    async def check_config(self) -> None:
        if self.directory is not None and Path(self.directory).is_dir():
            await super().check_config()
