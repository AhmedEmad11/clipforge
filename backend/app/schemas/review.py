"""API shapes for the review queue, trimming, downloads and the Log (FR-REV, FR-LOG)."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.clips import (
    ClipOut,
    ClipStatusT,
    LayoutT,
    OutputStateT,
    PlatformT,
    PostLinkOut,
    RenderStatusT,
)


class QueueClip(ClipOut):
    """One row of the review queue: everything the queue shows, in one call (NFR-P3)."""

    source_name: str
    campaign_id: UUID | None = Field(default=None, description="Campaign of the video.")
    campaign_name: str | None = None
    hook: str | None = Field(description="The candidate's hook line.")
    reason: str | None = Field(description="Why the candidate was picked.")
    post_link_count: int


class ClipPage(BaseModel):
    items: list[QueueClip]
    total: int = Field(description="Clips matching the filters, ignoring limit and offset.")
    limit: int
    offset: int


class ClipPatch(BaseModel):
    """Status, notes, title and reject reason. Fields left out are unchanged; `notes` or
    `title` of null clears them. `reject_reason` only applies when the status is rejected."""

    model_config = ConfigDict(extra="forbid")

    status: ClipStatusT | None = None
    notes: str | None = Field(default=None, max_length=5000)
    reject_reason: str | None = Field(default=None, max_length=500)
    title: str | None = Field(default=None, max_length=200)
    override_reason: str | None = Field(
        default=None,
        max_length=500,
        description="Keep a clip although a campaign check fails: why the owner accepts it "
        "(FR-CMP-10). Required then, ignored otherwise.",
    )


class ContextWord(BaseModel):
    idx: int
    start_s: float
    end_s: float
    text: str
    in_clip: bool


class ClipContext(BaseModel):
    """Transcript words around a version, for trimming word by word (FR-REV-03)."""

    clip_id: UUID
    version_id: UUID
    start_s: float
    end_s: float
    source_duration_s: float | None
    words: list[ContextWord]


class ManualClipRequest(BaseModel):
    """Give either a word range or a time range (FR-REV-07). Times snap to word boundaries."""

    model_config = ConfigDict(extra="forbid")

    start_word: int | None = Field(default=None, ge=0)
    end_word: int | None = Field(default=None, ge=0)
    start_s: float | None = Field(default=None, ge=0)
    end_s: float | None = Field(default=None, gt=0)
    title: str | None = Field(default=None, max_length=200)
    layout: LayoutT | None = None
    caption_style: str | None = None
    hook_text: str | None = Field(default=None, max_length=400)


class PostLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: PlatformT
    url: str
    posted_at: datetime | date | None = Field(
        default=None, description="A date or a UTC datetime. Defaults to now."
    )


class PostLinkPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: PlatformT | None = None
    url: str | None = None
    posted_at: datetime | date | None = None


class PostLinkCreated(PostLinkOut):
    clip_status: ClipStatusT = Field(description="The clip's status after the link was added.")


class HookAlternativesOut(BaseModel):
    status: Literal["none", "queued", "running", "done", "failed"]
    hooks: list[str]
    error: str | None
    model: str | None
    requested_at: datetime | None
    finished_at: datetime | None


class LogClip(BaseModel):
    id: UUID
    title: str | None
    origin: Literal["detected", "manual"]
    status: ClipStatusT
    notes: str | None
    reject_reason: str | None
    score: float | None
    rank: int | None
    duration_s: float | None
    render_status: RenderStatusT | None
    thumbnail_url: str | None
    video_url: str | None
    output_state: OutputStateT
    created_at: datetime
    post_links: list[PostLinkOut]
    rules_passed: bool | None = Field(
        default=None, description="Campaign checks of the current version; null if none ran."
    )
    rules_override_reason: str | None = Field(
        default=None, description="Why the clip was kept although a check failed (FR-CMP-10)."
    )


class LogSource(BaseModel):
    id: UUID
    name: str
    origin: str
    status: str
    duration_s: float | None
    created_at: datetime
    status_counts: dict[str, int]
    campaign_id: UUID | None = None
    campaign_name: str | None = None
    clips: list[LogClip]


class LogPage(BaseModel):
    items: list[LogSource]
    total: int
    limit: int
    offset: int
