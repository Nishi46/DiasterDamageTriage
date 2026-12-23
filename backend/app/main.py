from fastapi import FastAPI

from app.api.errors import install_error_handlers
from app.api.routers import health

API_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    app = FastAPI(title="Disaster damage triage")
    install_error_handlers(app)
    app.include_router(health.router, prefix=API_PREFIX)
    return app
