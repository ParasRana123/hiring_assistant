"""FastAPI application entrypoint for Hiring Radar."""

from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    auth,
    health,
    linkedin,
    monitoring,
    opportunities,
    settings as settings_routes,
    watchlist,
)
from app.api.routes.watchlist import ensure_default_watchlist_seeded
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.session import SessionLocal, init_db
from app.workers.scheduler import start_scheduler, stop_scheduler

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize logging, database schema, default watchlist, and background scheduler."""
    settings = get_settings()
    setup_logging("DEBUG" if settings.debug else "INFO")
    init_db()
    if settings.enable_scheduler:
        db = SessionLocal()
        try:
            ensure_default_watchlist_seeded(db, only_if_empty=True)
        finally:
            db.close()
    start_scheduler()
    logger.info("Hiring Radar API started", extra={"event": "startup"})
    yield
    stop_scheduler()
    logger.info("Hiring Radar API shutting down", extra={"event": "shutdown"})


def create_app() -> FastAPI:
    """Create and configure FastAPI instance."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="AI-powered internship and fresher hiring intelligence platform",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(linkedin.router)
    app.include_router(opportunities.router)
    app.include_router(watchlist.router)
    app.include_router(settings_routes.router)
    app.include_router(monitoring.router)
    return app


app = create_app()
