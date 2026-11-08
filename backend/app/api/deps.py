from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.adapters.storage import get_storage
from app.db import get_session
from app.pipeline.stages import get_registry
from app.services.app_settings import effective_settings
from app.services.inbox import InboxService
from app.services.sources import SourceService


def get_source_service(session: Annotated[Session, Depends(get_session)]) -> SourceService:
    return SourceService(
        session=session,
        settings=effective_settings(session),
        storage=get_storage(),
        registry=get_registry(),
    )


SourceServiceDep = Annotated[SourceService, Depends(get_source_service)]


def get_inbox_service(session: Annotated[Session, Depends(get_session)]) -> InboxService:
    return InboxService(
        session=session,
        settings=effective_settings(session),
        storage=get_storage(),
        registry=get_registry(),
    )


InboxServiceDep = Annotated[InboxService, Depends(get_inbox_service)]
