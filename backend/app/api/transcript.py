"""Transcript and original-media playback for a source (FR-TRN-04)."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.adapters.storage import get_storage
from app.db import get_session
from app.schemas.sources import ErrorDetail
from app.schemas.transcript import TranscriptOut
from app.services.transcript import TranscriptService

router = APIRouter(prefix="/sources", tags=["transcript"])

_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"model": ErrorDetail}}


def get_transcript_service(session: Annotated[Session, Depends(get_session)]) -> TranscriptService:
    return TranscriptService(session=session, storage=get_storage())


ServiceDep = Annotated[TranscriptService, Depends(get_transcript_service)]


@router.get(
    "/{source_id}/transcript",
    operation_id="get_transcript",
    response_model=TranscriptOut,
    responses=_NOT_FOUND,
)
def get_transcript(source_id: UUID, service: ServiceDep) -> TranscriptOut:
    return service.get_transcript(source_id)


@router.get(
    "/{source_id}/media",
    operation_id="get_source_media",
    response_class=FileResponse,
    responses={
        200: {"content": {"video/*": {}}, "description": "The original video"},
        206: {"content": {"video/*": {}}, "description": "Partial content (Range request)"},
        **_NOT_FOUND,
    },
)
def get_source_media(source_id: UUID, service: ServiceDep) -> FileResponse:
    """Stream the original video. FileResponse answers HTTP Range requests (seeking)."""
    path, media_type = service.media_file(source_id)
    return FileResponse(path, media_type=media_type, content_disposition_type="inline")
