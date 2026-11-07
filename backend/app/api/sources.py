"""Thin HTTP layer for sources. Logic lives in app.services.sources."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from app.api.deps import SourceServiceDep
from app.schemas.sources import (
    ErrorDetail,
    LanguageUpdate,
    OffsetConflict,
    SourceDetail,
    SourceList,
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
