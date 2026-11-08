"""System status, disk usage and per-source cleanup (NFR-R3, NFR-U2)."""

import shutil
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import __version__
from app.adapters.llm.ollama import OllamaClient
from app.adapters.storage import get_storage
from app.db import get_engine, get_session
from app.queue import QUEUE_DEFAULT, QUEUE_GPU, QUEUE_RENDER, get_queue, get_redis
from app.schemas.sources import ErrorDetail
from app.schemas.system import CleanupRequest, CleanupResult, DiskReport
from app.services import health as svc
from app.services.app_settings import effective_settings
from app.services.disk import DiskService

router = APIRouter(tags=["system"])

LOW_DISK_BYTES = 10 * 1024**3


def _disk_service(session: Annotated[Session, Depends(get_session)]) -> DiskService:
    return DiskService(session=session, settings=effective_settings(session), storage=get_storage())


DiskDep = Annotated[DiskService, Depends(_disk_service)]


@router.get("/system/status", response_model=svc.SystemStatus)
def system_status(session: Annotated[Session, Depends(get_session)]) -> svc.SystemStatus:
    """Health checks plus queue depths, worker presence, free disk and Ollama state."""
    settings = effective_settings(session)
    ollama = OllamaClient(settings.ollama_url)
    base = svc.build_report(
        __version__,
        {
            "database": lambda: svc.check_database(get_engine()),
            "redis": lambda: svc.check_redis(get_redis()),
            "ollama": lambda: svc.check_ollama(ollama, settings.ollama_model),
        },
    )
    queues = [
        svc.queue_info(name, get_queue(name)) for name in (QUEUE_DEFAULT, QUEUE_GPU, QUEUE_RENDER)
    ]
    media = Path(settings.media_dir)
    try:
        usage = shutil.disk_usage(media if media.exists() else media.parent)
        disk = svc.DiskFree(path=str(media), total_bytes=usage.total, free_bytes=usage.free)
    except OSError:
        disk = svc.DiskFree(path=str(media), total_bytes=0, free_bytes=0)
    info = svc.ollama_info(ollama, settings.ollama_url, settings.ollama_model)
    return svc.SystemStatus(
        status=base.status,
        version=base.version,
        checks=base.checks,
        queues=queues,
        disk=disk,
        ollama=info,
        warnings=svc.system_warnings(queues, info, disk, LOW_DISK_BYTES),
    )


@router.get("/system/disk", response_model=DiskReport)
def system_disk(service: DiskDep) -> DiskReport:
    """Bytes per source by kind (original, audio, signals, renders, other) plus free space."""
    return service.report()


_ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorDetail},
    409: {"model": ErrorDetail},
}


@router.post("/sources/{source_id}/cleanup", response_model=CleanupResult, responses=_ERRORS)
def cleanup_source(
    source_id: UUID, service: DiskDep, body: CleanupRequest | None = None
) -> CleanupResult:
    """Delete regenerable intermediates. Never the original, current renders or output files."""
    flag = body.include_old_versions if body else False
    return service.cleanup(source_id, include_old_versions=flag)
