"""FastAPI application factory."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import (
    campaigns,
    candidates,
    clips,
    health,
    inbox,
    jobs,
    review,
    sources,
    system,
    transcript,
)
from app.api import settings as settings_api
from app.api.errors import install_error_handlers
from app.config import get_settings
from app.logging import configure_logging


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(title="ClipForge", version=__version__)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router, prefix="/api")
    app.include_router(jobs.router, prefix="/api")
    app.include_router(sources.router, prefix="/api")
    app.include_router(campaigns.router, prefix="/api")
    app.include_router(transcript.router, prefix="/api")
    app.include_router(candidates.router, prefix="/api")
    # review first: /clips/download.zip must be matched before /clips/{clip_id}
    app.include_router(review.router, prefix="/api")
    app.include_router(clips.router, prefix="/api")
    app.include_router(inbox.router, prefix="/api")
    app.include_router(settings_api.router, prefix="/api")
    app.include_router(system.router, prefix="/api")
    install_error_handlers(app)
    return app


app = create_app()
