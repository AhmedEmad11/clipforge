"""Highlight candidates and the Ask Claude round trip (FR-HLT-05, FR-HLT-10, FR-HLT-11)."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.adapters.storage import get_storage
from app.db import get_session
from app.schemas.highlights import CandidateOut, ImportErrorOut, ImportRequest
from app.schemas.sources import ErrorDetail
from app.services.app_settings import effective_settings
from app.services.candidates import CandidateService

router = APIRouter(prefix="/sources", tags=["candidates"])

_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"model": ErrorDetail}}


def get_candidate_service(session: Annotated[Session, Depends(get_session)]) -> CandidateService:
    return CandidateService(
        session=session, settings=effective_settings(session), storage=get_storage()
    )


ServiceDep = Annotated[CandidateService, Depends(get_candidate_service)]


@router.get(
    "/{source_id}/candidates",
    operation_id="list_candidates",
    response_model=list[CandidateOut],
    responses=_NOT_FOUND,
)
def list_candidates(
    source_id: UUID,
    service: ServiceDep,
    all: Annotated[  # noqa: A002
        bool, Query(description="Also list dropped candidates, with the reason they were dropped.")
    ] = False,
) -> list[CandidateOut]:
    return [CandidateOut.model_validate(c) for c in service.list_candidates(source_id, all)]


@router.get(
    "/{source_id}/claude-bundle",
    operation_id="get_claude_bundle",
    response_class=Response,
    responses={
        200: {"content": {"text/markdown": {}}, "description": "Prompt bundle file to download"},
        409: {"model": ErrorDetail},
        **_NOT_FOUND,
    },
)
def get_claude_bundle(source_id: UUID, service: ServiceDep) -> Response:
    filename, text = service.claude_bundle(source_id)
    return Response(
        content=text,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/{source_id}/candidates/import",
    operation_id="import_candidates",
    response_model=list[CandidateOut],
    responses={422: {"model": ImportErrorOut}, 409: {"model": ErrorDetail}, **_NOT_FOUND},
)
def import_candidates(
    source_id: UUID, body: ImportRequest, service: ServiceDep
) -> list[CandidateOut]:
    """Import the JSON Claude returned. The file's text goes in `content`."""
    return [
        CandidateOut.model_validate(c) for c in service.import_candidates(source_id, body.content)
    ]
