from fastapi import APIRouter, Request

from app import __version__
from app.adapters.llm.ollama import OllamaClient
from app.db import get_engine
from app.queue import get_redis
from app.services import health as svc
from app.services.app_settings import effective_settings

router = APIRouter()


@router.get("/health", response_model=svc.HealthResponse)
def health(request: Request) -> svc.HealthResponse:
    settings = effective_settings()
    return svc.build_report(
        __version__,
        {
            "database": lambda: svc.check_database(get_engine()),
            "redis": lambda: svc.check_redis(get_redis()),
            "ollama": lambda: svc.check_ollama(
                OllamaClient(settings.ollama_url), settings.ollama_model
            ),
        },
    )
