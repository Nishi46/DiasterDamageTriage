from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.deps import build_description_writer, build_stream_hub
from app.api.errors import install_error_handlers
from app.api.routers import auth, health, incident, incidents, report_photo, reports, stream
from app.api.routers import config as config_router
from app.api.routers import work_orders as work_orders_router
from app.config import Settings, get_settings
from app.db.session import get_session_factory
from app.priority.rules import load_rules
from app.stream.hub import StreamHub
from app.stream.shutdown import close_on_exit_signals
from app.work_orders.rules import load_work_order_rules

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None, *, stream_hub: StreamHub | None = None) -> FastAPI:
    """`stream_hub` lets tests supply a hub on their own database; the app builds one."""
    resolved = settings or get_settings()
    # An invalid rules file raises here, so the api never starts with half a rule set.
    rules = load_rules(resolved.priority_rules_path)
    # The same for the work order rules and prompt (Feature 8).
    work_order_rules = load_work_order_rules(resolved.work_order_rules_path)
    work_order_writer = build_description_writer(resolved)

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
    app.state.work_order_rules = work_order_rules
    app.state.work_order_writer = work_order_writer
    install_error_handlers(app)
    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(incidents.router, prefix=API_PREFIX)
    app.include_router(incident.router, prefix=API_PREFIX)
    app.include_router(config_router.router, prefix=API_PREFIX)
    app.include_router(reports.router, prefix=API_PREFIX)
    app.include_router(report_photo.router, prefix=API_PREFIX)
    app.include_router(stream.router, prefix=API_PREFIX)
    app.include_router(work_orders_router.router, prefix=API_PREFIX)
    return app
