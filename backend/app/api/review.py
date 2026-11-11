"""Review queue, keep/reject, trimming context, manual clips, downloads, post links, hook
alternatives and the Log (FR-REV-01..09, FR-LOG-01..05)."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.adapters.storage import get_storage
from app.config import get_settings
from app.db import get_session
from app.schemas.campaigns import KeepBlocked, ManualChecksIn
from app.schemas.clips import ClipDetail, ClipStatusT, ClipVersionOut, PostLinkOut, RenderStatusT
from app.schemas.review import (
    ClipContext,
    ClipPage,
    ClipPatch,
    HookAlternativesOut,
    LogPage,
    ManualClipRequest,
    PostLinkCreated,
    PostLinkIn,
    PostLinkPatch,
)
from app.schemas.sources import ErrorDetail
from app.services.app_settings import effective_settings
from app.services.campaign_checks import CampaignCheckService
from app.services.hooks import HookService
from app.services.links import LinkService
from app.services.review import ReviewService, SortT
from app.services.zipstream import stream_zip

router = APIRouter(tags=["review"])

_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"model": ErrorDetail}}
_INVALID: dict[int | str, dict[str, Any]] = {422: {"model": ErrorDetail}}
_CONFLICT: dict[int | str, dict[str, Any]] = {409: {"model": ErrorDetail}}


def get_review_service(session: Annotated[Session, Depends(get_session)]) -> ReviewService:
    return ReviewService(
        session=session, settings=effective_settings(session), storage=get_storage()
    )


def get_link_service(session: Annotated[Session, Depends(get_session)]) -> LinkService:
    return LinkService(session=session, settings=effective_settings(session), storage=get_storage())


def get_hook_service(session: Annotated[Session, Depends(get_session)]) -> HookService:
    return HookService(session=session, settings=effective_settings(session))


def get_review_reader(session: Annotated[Session, Depends(get_session)]) -> ReviewService:
    """For read-only lists: they use no overridable setting, so skipping the settings query keeps
    the queue at two statements (NFR-P3)."""
    return ReviewService(session=session, settings=get_settings(), storage=get_storage())


def get_link_reader(session: Annotated[Session, Depends(get_session)]) -> LinkService:
    return LinkService(session=session, settings=get_settings(), storage=get_storage())


def get_check_service(session: Annotated[Session, Depends(get_session)]) -> CampaignCheckService:
    return CampaignCheckService(session=session)


CheckDep = Annotated[CampaignCheckService, Depends(get_check_service)]
ReviewDep = Annotated[ReviewService, Depends(get_review_service)]
ReviewReadDep = Annotated[ReviewService, Depends(get_review_reader)]
LinkReadDep = Annotated[LinkService, Depends(get_link_reader)]
LinkDep = Annotated[LinkService, Depends(get_link_service)]
HookDep = Annotated[HookService, Depends(get_hook_service)]


@router.get("/clips", operation_id="list_review_queue", response_model=ClipPage)
def list_review_queue(
    service: ReviewReadDep,
    source_id: UUID | None = None,
    campaign_id: Annotated[
        UUID | None, Query(description="Only clips of videos in this campaign.")
    ] = None,
    status: Annotated[
        list[ClipStatusT] | None, Query(description="Repeat to allow several.")
    ] = None,
    render_state: Annotated[
        list[RenderStatusT] | None, Query(description="Render state of the current version.")
    ] = None,
    sort: Annotated[SortT, Query(description="score = best first (default).")] = "score",
    limit: Annotated[int | None, Query(ge=1, le=500)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ClipPage:
    """The review queue: clips of all sources with everything the queue shows, in one call."""
    return service.queue(
        source_id=source_id,
        campaign_id=campaign_id,
        statuses=list(status or []),
        render_states=list(render_state or []),
        sort=sort,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/clips/download.zip",
    operation_id="download_clips_zip",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/zip": {}}}, **_CONFLICT, **_INVALID, **_NOT_FOUND},
)
def download_clips_zip(
    service: ReviewDep,
    clip_id: Annotated[list[UUID] | None, Query(description="Repeat for each clip.")] = None,
    source_id: Annotated[UUID | None, Query(description="All clips of this source.")] = None,
    status: Annotated[
        ClipStatusT | None, Query(description="With source_id: only clips with this status.")
    ] = "kept",
) -> StreamingResponse:
    """A ZIP of MP4s, streamed. Pick clips with `clip_id`, or a whole source (kept clips unless
    `status` says otherwise). Clips without a finished render are skipped."""
    items, skipped = service.zip_items(
        clip_ids=list(clip_id or []), source_id=source_id, status=status
    )
    return StreamingResponse(
        stream_zip([(i.path, i.arcname) for i in items]),
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="clipforge-clips.zip"',
            "X-Skipped-Clips": str(skipped),
        },
    )


@router.patch(
    "/clips/{clip_id}",
    operation_id="update_clip",
    response_model=ClipDetail,
    responses={**_NOT_FOUND, **_INVALID, 409: {"model": KeepBlocked}},
)
def update_clip(clip_id: UUID, body: ClipPatch, service: ReviewDep) -> ClipDetail:
    """Keep, reject or reset a clip, set notes, title or the reject reason. Keeping copies the
    MP4 to the output folder; rejecting or resetting removes it. `output_error` says if that
    copy failed.

    For a video in a campaign, `status: "kept"` is refused with 409 (`code:
    "campaign_rules_failed"`, `failed_rules`) while a campaign check fails. Send the same
    request again with `override_reason` set to a non-empty text to keep it anyway (FR-CMP-10)."""
    return service.patch(clip_id, body)


@router.put(
    "/clip-versions/{version_id}/manual-checks",
    operation_id="set_manual_checks",
    response_model=ClipVersionOut,
    responses={**_NOT_FOUND, **_INVALID},
)
def set_manual_checks(version_id: UUID, body: ManualChecksIn, service: CheckDep) -> ClipVersionOut:
    """Tick or untick manual checks of a clip version; the version is checked again."""
    return service.set_manual_checks(version_id, body)


@router.post(
    "/clip-versions/{version_id}/rule-checks",
    operation_id="recheck_version",
    response_model=ClipVersionOut,
    responses={**_NOT_FOUND, **_INVALID, **_CONFLICT},
)
def recheck_version(version_id: UUID, service: CheckDep) -> ClipVersionOut:
    """Check a rendered version again against the campaign's current checklist."""
    return service.recheck(version_id)


@router.get(
    "/clips/{clip_id}/context",
    operation_id="get_clip_context",
    response_model=ClipContext,
    responses=_NOT_FOUND,
)
def get_clip_context(
    clip_id: UUID,
    service: ReviewDep,
    version_id: UUID | None = None,
    margin_s: Annotated[float | None, Query(ge=0, le=120)] = None,
) -> ClipContext:
    """Transcript words around the clip (latest version unless `version_id`), for trimming."""
    return service.context(clip_id, version_id=version_id, margin_s=margin_s)


@router.get(
    "/clips/{clip_id}/download",
    operation_id="download_clip",
    response_class=FileResponse,
    responses={200: {"content": {"video/mp4": {}}}, **_CONFLICT, **_NOT_FOUND},
)
def download_clip(
    clip_id: UUID, service: ReviewDep, version_id: UUID | None = None
) -> FileResponse:
    """The MP4 as a download with a readable file name (current version unless `version_id`)."""
    path, name = service.download_one(clip_id, version_id)
    return FileResponse(path, media_type="video/mp4", filename=name)


@router.post(
    "/clips/{clip_id}/hook-alternatives",
    operation_id="request_hook_alternatives",
    response_model=HookAlternativesOut,
    status_code=202,
    responses=_NOT_FOUND,
)
def request_hook_alternatives(clip_id: UUID, service: HookDep) -> HookAlternativesOut:
    """Ask the local model for 3 other hooks. Returns the request already running, if any.
    Poll GET until status is done or failed (a cold model load can take several minutes)."""
    return service.request(clip_id)


@router.get(
    "/clips/{clip_id}/hook-alternatives",
    operation_id="get_hook_alternatives",
    response_model=HookAlternativesOut,
    responses=_NOT_FOUND,
)
def get_hook_alternatives(clip_id: UUID, service: HookDep) -> HookAlternativesOut:
    return service.get(clip_id)


@router.post(
    "/sources/{source_id}/clips",
    operation_id="create_manual_clip",
    response_model=ClipDetail,
    status_code=201,
    responses={**_NOT_FOUND, **_INVALID, **_CONFLICT},
)
def create_manual_clip(source_id: UUID, body: ManualClipRequest, service: ReviewDep) -> ClipDetail:
    """Cut a clip from a transcript selection (word range or time range) and render it."""
    return service.create_manual(source_id, body)


@router.get(
    "/clips/{clip_id}/post-links",
    operation_id="list_post_links",
    response_model=list[PostLinkOut],
    responses=_NOT_FOUND,
)
def list_post_links(clip_id: UUID, service: LinkDep) -> list[PostLinkOut]:
    return service.list_links(clip_id)


@router.post(
    "/clips/{clip_id}/post-links",
    operation_id="add_post_link",
    response_model=PostLinkCreated,
    status_code=201,
    responses={**_NOT_FOUND, **_INVALID},
)
def add_post_link(clip_id: UUID, body: PostLinkIn, service: LinkDep) -> PostLinkCreated:
    """Record where the owner posted a clip. The first link marks the clip posted. The URL is
    only stored: ClipForge never opens it."""
    return service.add(clip_id, body)


@router.patch(
    "/post-links/{link_id}",
    operation_id="update_post_link",
    response_model=PostLinkOut,
    responses={**_NOT_FOUND, **_INVALID},
)
def update_post_link(link_id: UUID, body: PostLinkPatch, service: LinkDep) -> PostLinkOut:
    return service.update(link_id, body)


@router.delete(
    "/post-links/{link_id}",
    operation_id="delete_post_link",
    status_code=204,
    responses=_NOT_FOUND,
)
def delete_post_link(link_id: UUID, service: LinkDep) -> Response:
    service.delete(link_id)
    return Response(status_code=204)


@router.get("/log", operation_id="get_log", response_model=LogPage)
def get_log(
    service: LinkReadDep,
    source_id: UUID | None = None,
    campaign_id: Annotated[UUID | None, Query(description="Only videos in this campaign.")] = None,
    status: Annotated[ClipStatusT | None, Query(description="Only clips with this status.")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> LogPage:
    """All videos (newest first) with their clips, statuses, notes and post links."""
    return service.log(
        source_id=source_id,
        campaign_id=campaign_id,
        status=status,
        limit=limit,
        offset=offset,
    )
