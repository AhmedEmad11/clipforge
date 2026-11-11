"""API shapes for clips, versions and render options (FR-RND-03/05/09)."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.campaigns import RuleChecksOut, WatermarkSnapshot

RenderStatusT = Literal["queued", "running", "done", "failed"]
ClipStatusT = Literal["to_review", "kept", "rejected", "posted"]
LayoutT = Literal["auto_crop", "fit_blur", "split"]
PlatformT = Literal["tiktok", "youtube_shorts", "instagram_reels", "other"]
OutputStateT = Literal["none", "pending", "copied"]


class CaptionOverridesIn(BaseModel):
    """Owner edits to the caption text. `words` maps a global word index to replacement text
    (empty text removes the word); `full_text` replaces all caption text and wins over `words`."""

    model_config = ConfigDict(extra="forbid")

    full_text: str | None = Field(default=None, max_length=5000)
    words: dict[str, str] | None = None

    @field_validator("words")
    @classmethod
    def _numeric_keys(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return value
        for key, text in value.items():
            if not key.isdigit():
                raise ValueError("word keys must be global word indices (digits)")
            if len(text) > 100:
                raise ValueError("a replacement word is at most 100 characters")
        return value


class RenderWarning(BaseModel):
    kind: str
    message: str
    platform: str | None = None
    limit_s: float | None = None


class ClipVersionOut(BaseModel):
    id: UUID
    clip_id: UUID
    version: int
    start_s: float
    end_s: float
    layout: LayoutT
    caption_style: str
    hook_text: str | None
    caption_overrides: dict[str, Any] | None
    thumbnail_time_s: float | None
    render_status: RenderStatusT
    progress: float | None
    attempts: int
    error: str | None
    width: int | None
    height: int | None
    fps: float | None
    duration_s: float | None
    warnings: list[RenderWarning]
    render_seconds: float | None
    created_at: datetime
    finished_at: datetime | None
    video_url: str | None = Field(description="Set when the render is done. Supports Range.")
    thumbnail_url: str | None
    watermark: WatermarkSnapshot | None = Field(
        default=None, description="The watermark this render carries, or null (FR-CMP-07)."
    )
    rule_results: RuleChecksOut | None = Field(
        default=None, description="Campaign checks of this render; null without a campaign."
    )
    manual_checks: dict[str, bool] = Field(
        default_factory=dict, description="Ticked manual checks by check id (FR-CMP-09)."
    )
    rules_override_reason: str | None = Field(
        default=None, description="Why the clip was kept although a check failed (FR-CMP-10)."
    )


class ClipOut(BaseModel):
    id: UUID
    source_id: UUID
    candidate_id: UUID | None
    status: ClipStatusT
    notes: str | None
    created_at: datetime
    origin: Literal["detected", "manual"]
    title: str | None = Field(description="The owner's title, else the candidate's title.")
    score: float | None
    rank: int | None
    reject_reason: str | None
    output_path: str | None = Field(
        description="Path of the copy in the output folder, relative to it (kept/posted clips)."
    )
    output_state: OutputStateT = Field(
        description="none: not kept. pending: kept, waiting for a finished render. "
        "copied: the file is in the output folder."
    )
    version_count: int
    current_version: ClipVersionOut | None


class PostLinkOut(BaseModel):
    id: UUID
    clip_id: UUID
    platform: PlatformT
    url: str
    posted_at: datetime
    created_at: datetime


class ClipDetail(ClipOut):
    campaign_id: UUID | None = Field(default=None, description="Campaign of the clip's video.")
    campaign_name: str | None = None
    versions: list[ClipVersionOut]
    post_links: list[PostLinkOut]
    output_error: str | None = Field(
        default=None,
        description="Set on a status change when the copy to the output folder failed.",
    )


class RecutRequest(BaseModel):
    """Every field is optional; what is left out is copied from the clip's latest version.
    `hook_text` of "" removes the hook; `caption_overrides` of {} clears earlier text edits."""

    model_config = ConfigDict(extra="forbid")

    start_s: float | None = Field(default=None, ge=0)
    end_s: float | None = Field(default=None, gt=0)
    layout: LayoutT | None = None
    caption_style: str | None = None
    hook_text: str | None = Field(default=None, max_length=400)
    caption_overrides: CaptionOverridesIn | None = None
    thumbnail_time_s: float | None = Field(default=None, ge=0)


class LayoutOption(BaseModel):
    id: LayoutT
    label: str
    description: str


class CaptionStyleOption(BaseModel):
    id: str
    label: str
    font: str
    size: int
    uppercase: bool
    primary_colour: str
    highlight_colour: str


class RenderOptions(BaseModel):
    layouts: list[LayoutOption]
    caption_styles: list[CaptionStyleOption]
    default_layout: LayoutT
    hook_seconds: float
    platform_limits_s: dict[str, float]
    clip_min_s: float
    clip_max_s: float
