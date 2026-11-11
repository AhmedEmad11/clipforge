"""Campaigns: rules, files, checklist draft and watermark (FR-CMP-01..05)."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.adapters.storage import get_storage
from app.api.rawbody import RAW_BODY, read_limited_body
from app.core import campaigns as cr
from app.db import get_session
from app.schemas.campaigns import (
    CampaignCreate,
    CampaignFileOut,
    CampaignList,
    CampaignOut,
    CampaignPatch,
    CampaignStatusT,
    ChecklistDraftOut,
    ChecklistDraftStart,
    WatermarkSettingsIn,
)
from app.schemas.sources import ErrorDetail
from app.services.app_settings import effective_settings
from app.services.campaign_draft import ChecklistDraftService
from app.services.campaigns import CampaignService

router = APIRouter(prefix="/campaigns", tags=["campaigns"])

_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"model": ErrorDetail}}
_INVALID: dict[int | str, dict[str, Any]] = {422: {"model": ErrorDetail}}
_CONFLICT: dict[int | str, dict[str, Any]] = {409: {"model": ErrorDetail}}


def get_campaign_service(session: Annotated[Session, Depends(get_session)]) -> CampaignService:
    return CampaignService(
        session=session, settings=effective_settings(session), storage=get_storage()
    )


def get_draft_service(session: Annotated[Session, Depends(get_session)]) -> ChecklistDraftService:
    return ChecklistDraftService(session=session, settings=effective_settings(session))


ServiceDep = Annotated[CampaignService, Depends(get_campaign_service)]
DraftDep = Annotated[ChecklistDraftService, Depends(get_draft_service)]


@router.get("", operation_id="list_campaigns", response_model=CampaignList)
def list_campaigns(
    service: ServiceDep,
    status: Annotated[CampaignStatusT | None, Query(description="Only this status.")] = None,
) -> CampaignList:
    return CampaignList(items=service.list(status))


@router.post(
    "",
    operation_id="create_campaign",
    response_model=CampaignOut,
    status_code=201,
    responses={**_CONFLICT, **_INVALID},
)
def create_campaign(body: CampaignCreate, service: ServiceDep) -> CampaignOut:
    return service.create(body)


@router.get(
    "/{campaign_id}", operation_id="get_campaign", response_model=CampaignOut, responses=_NOT_FOUND
)
def get_campaign(campaign_id: UUID, service: ServiceDep) -> CampaignOut:
    return service.get_out(campaign_id)


@router.patch(
    "/{campaign_id}",
    operation_id="update_campaign",
    response_model=CampaignOut,
    responses={**_NOT_FOUND, **_CONFLICT, **_INVALID},
)
def update_campaign(campaign_id: UUID, body: CampaignPatch, service: ServiceDep) -> CampaignOut:
    """Edit the campaign, its rules text or its checklist (the checklist is replaced whole)."""
    return service.update(campaign_id, body)


@router.delete(
    "/{campaign_id}",
    operation_id="delete_campaign",
    status_code=204,
    responses={**_NOT_FOUND, **_CONFLICT},
)
def delete_campaign(campaign_id: UUID, service: ServiceDep) -> Response:
    """Refused (409) while videos are linked: set the campaign to ended instead."""
    service.delete(campaign_id)
    return Response(status_code=204)


# ---- rules files (FR-CMP-02) ---------------------------------------------------------------


@router.post(
    "/{campaign_id}/files",
    operation_id="upload_campaign_file",
    response_model=CampaignFileOut,
    status_code=201,
    responses={**_NOT_FOUND, **_INVALID, 413: {"model": ErrorDetail}},
    openapi_extra=RAW_BODY,
)
async def upload_campaign_file(
    campaign_id: UUID,
    request: Request,
    service: ServiceDep,
    filename: Annotated[str, Query(min_length=1, max_length=500, description="Original name.")],
) -> CampaignFileOut:
    """The file is the raw request body (PDF, TXT, MD, PNG, JPG or WEBP, up to 20 MB)."""
    data = await read_limited_body(request, cr.MAX_RULE_FILE_BYTES, "file")
    return await run_in_threadpool(service.add_file, campaign_id, filename, data)


@router.get(
    "/{campaign_id}/files/{file_id}/download",
    operation_id="download_campaign_file",
    response_class=FileResponse,
    responses={200: {"content": {"application/octet-stream": {}}}, **_NOT_FOUND},
)
def download_campaign_file(
    campaign_id: UUID,
    file_id: UUID,
    service: ServiceDep,
    inline: Annotated[bool, Query(description="Show in the browser instead of saving.")] = False,
) -> FileResponse:
    path, filename, content_type = service.file_path(campaign_id, file_id)
    shown = "text/plain; charset=utf-8" if content_type.startswith("text/") else content_type
    return FileResponse(
        path,
        media_type=shown,
        filename=filename,
        content_disposition_type="inline" if inline else "attachment",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.delete(
    "/{campaign_id}/files/{file_id}",
    operation_id="delete_campaign_file",
    status_code=204,
    responses=_NOT_FOUND,
)
def delete_campaign_file(campaign_id: UUID, file_id: UUID, service: ServiceDep) -> Response:
    service.delete_file(campaign_id, file_id)
    return Response(status_code=204)


# ---- watermark (FR-CMP-05) -----------------------------------------------------------------


@router.put(
    "/{campaign_id}/watermark",
    operation_id="upload_campaign_watermark",
    response_model=CampaignOut,
    responses={**_NOT_FOUND, **_INVALID, 413: {"model": ErrorDetail}},
    openapi_extra=RAW_BODY,
)
async def upload_campaign_watermark(
    campaign_id: UUID,
    request: Request,
    service: ServiceDep,
    filename: Annotated[str, Query(min_length=1, max_length=500, description="Original name.")],
) -> CampaignOut:
    """The image is the raw request body (PNG or WEBP with transparency, or JPG; up to 5 MB).
    It replaces any earlier watermark. Existing clips are not re-rendered (FR-CMP-07)."""
    data = await read_limited_body(request, cr.MAX_WATERMARK_BYTES, "watermark image")
    return await run_in_threadpool(service.set_watermark, campaign_id, filename, data)


@router.patch(
    "/{campaign_id}/watermark",
    operation_id="update_campaign_watermark",
    response_model=CampaignOut,
    responses={**_NOT_FOUND, **_INVALID},
)
def update_campaign_watermark(
    campaign_id: UUID, body: WatermarkSettingsIn, service: ServiceDep
) -> CampaignOut:
    return service.update_watermark(campaign_id, body)


@router.delete(
    "/{campaign_id}/watermark",
    operation_id="delete_campaign_watermark",
    response_model=CampaignOut,
    responses=_NOT_FOUND,
)
def delete_campaign_watermark(campaign_id: UUID, service: ServiceDep) -> CampaignOut:
    return service.delete_watermark(campaign_id)


@router.get(
    "/{campaign_id}/watermark/image",
    operation_id="get_campaign_watermark_image",
    response_class=FileResponse,
    responses={200: {"content": {"image/*": {}}}, **_NOT_FOUND},
)
def get_campaign_watermark_image(campaign_id: UUID, service: ServiceDep) -> FileResponse:
    path, content_type = service.watermark_file(campaign_id)
    return FileResponse(
        path, media_type=content_type, headers={"X-Content-Type-Options": "nosniff"}
    )


# ---- checklist draft (FR-CMP-03) -------------------------------------------------------------


@router.post(
    "/{campaign_id}/checklist-draft",
    operation_id="request_checklist_draft",
    response_model=ChecklistDraftStart,
    status_code=202,
    responses={**_NOT_FOUND, **_INVALID},
)
def request_checklist_draft(campaign_id: UUID, service: DraftDep) -> ChecklistDraftStart:
    """Ask the local model to draft the checklist from the rules text and the TXT or MD files.
    Poll the job; nothing is saved until the owner saves the checklist with a PATCH."""
    return service.request(campaign_id)


@router.get(
    "/{campaign_id}/checklist-draft/{job_id}",
    operation_id="get_checklist_draft",
    response_model=ChecklistDraftOut,
    responses=_NOT_FOUND,
)
def get_checklist_draft(campaign_id: UUID, job_id: str, service: DraftDep) -> ChecklistDraftOut:
    return service.status(campaign_id, job_id)
