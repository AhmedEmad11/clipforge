from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.adapters.storage import StorageBackend
from app.config import Settings
from app.models.source import Source


@dataclass
class StageContext:
    """Everything a stage function may touch. Stages never talk to the queue."""

    source_id: UUID
    session: Session
    settings: Settings
    storage: StorageBackend
    report_progress: Callable[[float], None]

    def load_source(self) -> Source:
        from app.pipeline.errors import SourceDeletedError

        source = self.session.get(Source, self.source_id)
        if source is None:
            raise SourceDeletedError
        return source
