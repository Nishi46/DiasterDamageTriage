from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.errors import install_error_handlers
from app.api.routers import auth, health, incidents, reports
from app.api.routers import config as config_router
from app.config import MediaStoreKind, Settings, get_settings

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Disaster damage triage")
    install_error_handlers(app)
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(incidents.router, prefix=API_PREFIX)
    app.include_router(config_router.router, prefix=API_PREFIX)
    app.include_router(reports.router, prefix=API_PREFIX)
    _mount_local_media(app, settings)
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
