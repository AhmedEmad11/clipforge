"""Domain constants shared by models, schemas and services (pure, no I/O)."""

from enum import StrEnum


class SourceOrigin(StrEnum):
    UPLOAD = "upload"
    URL = "url"
    INBOX = "inbox"


class PermissionType(StrEnum):
    OWN_CONTENT = "own_content"
    CAMPAIGN_OR_CREATOR_PERMISSION = "campaign_or_creator_permission"
    OTHER = "other"


class SourceStatus(StrEnum):
    UPLOADING = "uploading"
    DOWNLOADING = "downloading"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class StageStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


PERMISSION_NOTE_MAX_LENGTH = 500
