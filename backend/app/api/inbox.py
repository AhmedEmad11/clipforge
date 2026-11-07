"""Thin HTTP layer for the inbox. Logic lives in app.services.inbox."""

from fastapi import APIRouter

from app.api.deps import InboxServiceDep
from app.schemas.inbox import InboxImport, InboxList
from app.schemas.sources import ErrorDetail, SourceDetail

router = APIRouter(prefix="/inbox", tags=["inbox"])


@router.get("", operation_id="list_inbox", response_model=InboxList)
def list_inbox(service: InboxServiceDep) -> InboxList:
    return service.list_pending()


@router.post(
    "/import",
    operation_id="import_inbox_file",
    response_model=SourceDetail,
    status_code=201,
    responses={
        404: {"model": ErrorDetail},
        409: {"model": ErrorDetail},
        422: {"model": ErrorDetail},
    },
)
def import_inbox_file(body: InboxImport, service: InboxServiceDep) -> SourceDetail:
    return service.import_manual(body)
