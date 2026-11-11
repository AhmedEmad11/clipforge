"""Thin HTTP layer for sources. Logic lives in app.services.sources."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from app.api.deps import SourceServiceDep
from app.api.rawbody import RAW_BODY, read_limited_body
from app.core.campaigns import MAX_WATERMARK_BYTES
from app.schemas.sources import (
    ErrorDetail,
    LanguageUpdate,
    OffsetConflict,
    SourceDetail,
    SourceList,
    SourcePatch,
    UploadCreate,
    UploadState,
    UrlSourceCreate,
)
from app.services.errors import PayloadTooLargeError

router = APIRouter(prefix="/sources", tags=["sources"])

_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"model": ErrorDetail}}


@router.post(
    "/uploads",
    operation_id="create_upload",
    response_model=UploadState,
    status_code=201,
    responses={422: {"model": ErrorDetail}},
)
def create_upload(body: UploadCreate, service: SourceServiceDep) -> UploadState:
    return service.create_upload(body)


@router.get(
    "/{source_id}/upload",
    operation_id="get_upload_state",
    response_model=UploadState,
    responses=_NOT_FOUND,
)
def get_upload_state(source_id: UUID, service: SourceServiceDep) -> UploadState:
    return service.get_upload_state(source_id)


@router.put(
    "/{source_id}/upload",
    operation_id="upload_chunk",
    response_model=UploadState,
    responses={
        404: {"model": ErrorDetail},
        409: {"model": OffsetConflict},
        413: {"model": ErrorDetail},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def upload_chunk(
    source_id: UUID,
    request: Request,
    service: SourceServiceDep,
    offset: Annotated[
        int, Query(ge=0, description="Bytes already sent; must equal received_bytes.")
    ],
) -> UploadState:
    part, received, allowed = await run_in_threadpool(service.prepare_chunk, source_id, offset)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > allowed:
        raise PayloadTooLargeError(_too_large_msg(allowed))
    written = 0
    too_large = False
    with part.open("ab") as handle:
        try:
            async for chunk in request.stream():
                if written + len(chunk) > allowed:
                    too_large = True
                    break
                await run_in_threadpool(handle.write, chunk)
                written += len(chunk)
        finally:
            handle.flush()
            if too_large:
                handle.truncate(received)
    if too_large:
        raise PayloadTooLargeError(_too_large_msg(allowed))
    return await run_in_threadpool(service.get_upload_state, source_id)


def _too_large_msg(allowed: int) -> str:
    return f"Chunk is larger than the {allowed} bytes allowed at this offset"


@router.post(
    "/{source_id}/upload/complete",
    operation_id="complete_upload",
    response_model=SourceDetail,
    responses={404: {"model": ErrorDetail}, 409: {"model": OffsetConflict}},
)
def complete_upload(source_id: UUID, service: SourceServiceDep) -> SourceDetail:
    return service.complete_upload(source_id)


@router.post(
    "",
    operation_id="create_url_source",
    response_model=SourceDetail,
    status_code=201,
    responses={422: {"model": ErrorDetail}},
)
def create_url_source(body: UrlSourceCreate, service: SourceServiceDep) -> SourceDetail:
    return service.create_url_source(body)


@router.get("", operation_id="list_sources", response_model=SourceList)
def list_sources(service: SourceServiceDep) -> SourceList:
    return SourceList(items=service.list_sources())


@router.get(
    "/{source_id}", operation_id="get_source", response_model=SourceDetail, responses=_NOT_FOUND
)
def get_source(source_id: UUID, service: SourceServiceDep) -> SourceDetail:
    return service.get_detail(source_id)


@router.patch(
    "/{source_id}",
    operation_id="update_source",
    response_model=SourceDetail,
    responses={404: {"model": ErrorDetail}, 422: {"model": ErrorDetail}},
)
def update_source(source_id: UUID, body: SourcePatch, service: SourceServiceDep) -> SourceDetail:
    """Change the campaign, watermark mode or watermark settings of a video. Clips that are
    already rendered keep the watermark they were rendered with; the next re-cut uses the new one
    (FR-CMP-07)."""
    return service.update_source(source_id, body)


@router.put(
    "/{source_id}/watermark",
    operation_id="upload_source_watermark",
    response_model=SourceDetail,
    responses={
        404: {"model": ErrorDetail},
        422: {"model": ErrorDetail},
        413: {"model": ErrorDetail},
    },
    openapi_extra=RAW_BODY,
)
async def upload_source_watermark(
    source_id: UUID,
    request: Request,
    service: SourceServiceDep,
    filename: Annotated[str, Query(min_length=1, max_length=500, description="Original name.")],
) -> SourceDetail:
    """The video's own watermark image is the raw request body (PNG, WEBP or JPG, up to 5 MB).
    Also sets the watermark mode to custom."""
    data = await read_limited_body(request, MAX_WATERMARK_BYTES, "watermark image")
    return await run_in_threadpool(service.set_custom_watermark, source_id, filename, data)


@router.delete(
    "/{source_id}/watermark",
    operation_id="delete_source_watermark",
    response_model=SourceDetail,
    responses=_NOT_FOUND,
)
def delete_source_watermark(source_id: UUID, service: SourceServiceDep) -> SourceDetail:
    return service.delete_custom_watermark(source_id)


@router.get(
    "/{source_id}/watermark/image",
    operation_id="get_source_watermark_image",
    response_class=FileResponse,
    responses={200: {"content": {"image/*": {}}}, **_NOT_FOUND},
)
def get_source_watermark_image(source_id: UUID, service: SourceServiceDep) -> FileResponse:
    path, content_type = service.custom_watermark_file(source_id)
    return FileResponse(
        path, media_type=content_type, headers={"X-Content-Type-Options": "nosniff"}
    )


@router.post(
    "/{source_id}/stages/{stage}/retry",
    operation_id="retry_stage",
    response_model=SourceDetail,
    status_code=202,
    responses={
        404: {"model": ErrorDetail},
        409: {"model": ErrorDetail},
        422: {"model": ErrorDetail},
    },
)
def retry_stage(source_id: UUID, stage: str, service: SourceServiceDep) -> SourceDetail:
    return service.retry_stage(source_id, stage)


@router.put(
    "/{source_id}/language",
    operation_id="set_source_language",
    response_model=SourceDetail,
    responses={
        404: {"model": ErrorDetail},
        409: {"model": ErrorDetail},
        422: {"model": ErrorDetail},
    },
)
def set_source_language(
    source_id: UUID, body: LanguageUpdate, service: SourceServiceDep
) -> SourceDetail:
    return service.set_language(source_id, body.language)


@router.delete("/{source_id}", operation_id="delete_source", status_code=204, responses=_NOT_FOUND)
def delete_source(source_id: UUID, service: SourceServiceDep) -> Response:
    service.delete_source(source_id)
    return Response(status_code=204)
