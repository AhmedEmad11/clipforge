"""Clips, versions and their media (FR-RND-01, FR-RND-09, FR-RND-10)."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.adapters.storage import get_storage
from app.db import get_session
from app.schemas.clips import ClipDetail, ClipOut, ClipVersionOut, RecutRequest, RenderOptions
from app.schemas.sources import ErrorDetail
from app.services.app_settings import effective_settings
from app.services.clips import ClipService

router = APIRouter(tags=["clips"])

_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"model": ErrorDetail}}


def get_clip_service(session: Annotated[Session, Depends(get_session)]) -> ClipService:
    return ClipService(session=session, settings=effective_settings(session), storage=get_storage())


ServiceDep = Annotated[ClipService, Depends(get_clip_service)]


@router.get("/render/options", operation_id="get_render_options", response_model=RenderOptions)
def get_render_options(service: ServiceDep) -> RenderOptions:
    """Layouts, caption styles and platform limits for the re-cut form."""
    return service.options()


@router.get(
    "/sources/{source_id}/clips",
    operation_id="list_clips",
    response_model=list[ClipOut],
    responses=_NOT_FOUND,
)
def list_clips(source_id: UUID, service: ServiceDep) -> list[ClipOut]:
    """Clips of a source, best candidate first, with the current version's render state."""
    return service.list_clips(source_id)


@router.get(
    "/clips/{clip_id}", operation_id="get_clip", response_model=ClipDetail, responses=_NOT_FOUND
)
def get_clip(clip_id: UUID, service: ServiceDep) -> ClipDetail:
    return service.get_clip(clip_id)


@router.post(
    "/clips/{clip_id}/versions",
    operation_id="recut_clip",
    response_model=ClipVersionOut,
    status_code=201,
    responses={422: {"model": ErrorDetail}, **_NOT_FOUND},
)
def recut_clip(clip_id: UUID, body: RecutRequest, service: ServiceDep) -> ClipVersionOut:
    """Re-cut: render a new version with the given changes. Earlier versions are kept."""
    return service.recut(clip_id, body)


@router.post(
    "/clip-versions/{version_id}/retry",
    operation_id="retry_clip_version",
    response_model=ClipVersionOut,
    responses={409: {"model": ErrorDetail}, **_NOT_FOUND},
)
def retry_clip_version(version_id: UUID, service: ServiceDep) -> ClipVersionOut:
    return service.retry(version_id)


@router.delete(
    "/clip-versions/{version_id}",
    operation_id="delete_clip_version",
    status_code=204,
    responses={409: {"model": ErrorDetail}, **_NOT_FOUND},
)
def delete_clip_version(version_id: UUID, service: ServiceDep) -> Response:
    service.delete_version(version_id)
    return Response(status_code=204)


@router.get(
    "/clip-versions/{version_id}/video",
    operation_id="get_clip_version_video",
    response_class=FileResponse,
    responses={200: {"content": {"video/mp4": {}}}, **_NOT_FOUND},
)
def get_clip_version_video(version_id: UUID, service: ServiceDep) -> FileResponse:
    """Stream the rendered MP4. FileResponse answers HTTP Range requests (seeking)."""
    path, media_type = service.media_file(version_id, "video")
    return FileResponse(path, media_type=media_type, content_disposition_type="inline")


@router.get(
    "/clip-versions/{version_id}/thumbnail",
    operation_id="get_clip_version_thumbnail",
    response_class=FileResponse,
    responses={200: {"content": {"image/jpeg": {}}}, **_NOT_FOUND},
)
def get_clip_version_thumbnail(version_id: UUID, service: ServiceDep) -> FileResponse:
    path, media_type = service.media_file(version_id, "thumbnail")
    return FileResponse(path, media_type=media_type, content_disposition_type="inline")
