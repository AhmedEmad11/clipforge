from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.core.enums import (
    PERMISSION_NOTE_MAX_LENGTH,
    PermissionType,
    SourceLanguage,
    SourceOrigin,
    SourceStatus,
    StageStatus,
)
from app.schemas.campaigns import (
    WatermarkModeT,
    WatermarkOut,
    WatermarkSettingsIn,
)

PermissionNote = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=PERMISSION_NOTE_MAX_LENGTH),
]


class _PermissionIn(BaseModel):
    permission_type: PermissionType
    permission_note: PermissionNote | None = Field(
        default=None,
        description="Short note proving authorization, e.g. a campaign name or link (FR-SRC-03). "
        "Required, except that a video with a campaign defaults to the campaign name.",
    )


class _CampaignIn(_PermissionIn):
    campaign_id: UUID | None = Field(default=None, description="Link the video to a campaign.")
    watermark_mode: WatermarkModeT | None = Field(
        default=None, description="campaign (default), custom (upload an image next) or none."
    )
    watermark_settings: WatermarkSettingsIn | None = Field(
        default=None, description="Settings for a custom watermark."
    )


class _LanguageIn(_CampaignIn):
    language: SourceLanguage | None = Field(
        default=None,
        description="Spoken language, en or ar. Omitted: the default_language setting (FR-TRN-06).",
    )


class LanguageUpdate(BaseModel):
    language: SourceLanguage


class UploadCreate(_LanguageIn):
    filename: str = Field(min_length=1, max_length=500)
    size_bytes: int = Field(gt=0)


class UrlSourceCreate(_LanguageIn):
    url: str = Field(min_length=1, max_length=2048)

    @field_validator("url")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class SourcePatch(BaseModel):
    """Change the campaign or watermark of a video (FR-CMP-04, FR-CMP-06). Fields left out are
    unchanged; `campaign_id` of null removes the campaign. Existing clips are not re-rendered."""

    model_config = ConfigDict(extra="forbid")

    campaign_id: UUID | None = None
    watermark_mode: WatermarkModeT | None = None
    watermark_settings: WatermarkSettingsIn | None = None
    permission_note: PermissionNote | None = None


class UploadState(BaseModel):
    source_id: UUID
    status: SourceStatus
    received_bytes: int
    total_bytes: int
    chunk_bytes: int


class StageRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    stage: str
    status: StageStatus
    attempts: int
    max_attempts: int
    progress: float | None
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    output_ref: dict[str, Any] | None


class SourceSummary(BaseModel):
    id: UUID
    origin: SourceOrigin
    url: str | None
    original_filename: str | None
    status: SourceStatus
    permission_type: PermissionType
    language: SourceLanguage
    campaign_id: UUID | None
    campaign_name: str | None
    watermark_mode: WatermarkModeT
    size_bytes: int | None
    duration_s: float | None
    width: int | None
    height: int | None
    created_at: datetime
    current_stage: str | None = Field(
        description="The stage that is running, queued or failed; otherwise the last finished one."
    )
    current_stage_status: StageStatus | None
    current_stage_progress: float | None
    error: str | None
    disk_usage_bytes: int


class SourceDetail(SourceSummary):
    permission_note: str
    custom_watermark: WatermarkOut = Field(
        description="The video's own watermark, used when watermark_mode is custom."
    )
    file_path: str | None
    fps: float | None
    video_codec: str | None
    audio_codec: str | None
    updated_at: datetime
    stages: list[StageRunOut]


class SourceList(BaseModel):
    items: list[SourceSummary]


class OffsetConflict(BaseModel):
    detail: str
    received_bytes: int


class ErrorDetail(BaseModel):
    detail: str
