from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.core.enums import PermissionType, SourceLanguage
from app.schemas.sources import PermissionNote


class InboxItemStatus(StrEnum):
    NEEDS_PERMISSION = "needs_permission"
    UNSUPPORTED = "unsupported"
    WAITING = "waiting"


class InboxItem(BaseModel):
    relative_path: str
    size_bytes: int
    modified_at: datetime
    status: InboxItemStatus
    reason: str | None = None


class InboxList(BaseModel):
    inbox_path_hint: str = Field(description="Host folder to show to the owner.")
    items: list[InboxItem]


class InboxImport(BaseModel):
    relative_path: str = Field(min_length=1, max_length=2000)
    permission_type: PermissionType
    permission_note: PermissionNote
    language: SourceLanguage | None = Field(
        default=None, description="en or ar. Omitted: the server's default_language (FR-SRC-10)."
    )
