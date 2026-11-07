from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.adapters.storage import get_storage
from app.config import get_settings
from app.db import get_session
from app.pipeline.stages import get_registry
from app.services.sources import SourceService


def get_source_service(session: Annotated[Session, Depends(get_session)]) -> SourceService:
    return SourceService(
        session=session,
        settings=get_settings(),
        storage=get_storage(),
        registry=get_registry(),
    )


SourceServiceDep = Annotated[SourceService, Depends(get_source_service)]
