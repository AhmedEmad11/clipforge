import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, utcnow


class Clip(TimestampMixin, Base):
    """One piece of content cut from a source. Its renders are `ClipVersion` rows (FR-RND-09);
    the review status and notes belong to the clip (FR-LOG-02, driven in Phase 5)."""

    __tablename__ = "clips"
    __table_args__ = (
        CheckConstraint(
            "status IN ('to_review', 'kept', 'rejected', 'posted')", name="ck_clips_status"
        ),
        CheckConstraint("origin IN ('detected', 'manual')", name="ck_clips_origin"),
        Index("ix_clips_source", "source_id"),
        Index("ix_clips_candidate", "candidate_id"),
        # Review queue filters (FR-REV-01, NFR-P3).
        Index("ix_clips_status", "status"),
        Index("ix_clips_source_status", "source_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False
    )
    # Candidate rows are rebuilt when detection re-runs, so the link may become null.
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="to_review")
    notes: Mapped[str | None] = mapped_column(Text)
    reject_reason: Mapped[str | None] = mapped_column(Text)  # only while rejected (FR-REV-02)
    # `manual` clips come from a transcript selection (FR-REV-07) and have no candidate.
    origin: Mapped[str] = mapped_column(String(16), nullable=False, default="detected")
    # Owner-chosen or manual title; the candidate's title is shown when this is empty.
    title: Mapped[str | None] = mapped_column(String(200))
    # Relative to settings.output_dir while the clip is kept or posted (FR-REV-09, ADR 0009).
    output_path: Mapped[str | None] = mapped_column(Text)

    versions: Mapped[list["ClipVersion"]] = relationship(
        back_populates="clip",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ClipVersion.version",
    )


class ClipVersion(Base):
    """One render of a clip with the settings that produced it. Versions are never edited after
    rendering: a re-cut adds a new one and the earlier ones stay until the owner deletes them."""

    __tablename__ = "clip_versions"
    __table_args__ = (
        UniqueConstraint("clip_id", "version", name="uq_clip_versions_clip_version"),
        CheckConstraint(
            "layout IN ('auto_crop', 'fit_blur', 'split')", name="ck_clip_versions_layout"
        ),
        CheckConstraint(
            "render_status IN ('queued', 'running', 'done', 'failed')",
            name="ck_clip_versions_render_status",
        ),
        CheckConstraint("end_s > start_s", name="ck_clip_versions_range"),
        Index("ix_clip_versions_status", "render_status"),
        Index("ix_clip_versions_clip_status", "clip_id", "render_status", "version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    clip_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clips.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    start_s: Mapped[float] = mapped_column(Float, nullable=False)
    end_s: Mapped[float] = mapped_column(Float, nullable=False)
    layout: Mapped[str] = mapped_column(String(16), nullable=False)
    caption_style: Mapped[str] = mapped_column(String(32), nullable=False)
    hook_text: Mapped[str | None] = mapped_column(Text)  # None or "" = no hook overlay
    # {"full_text": str} and/or {"words": {"<global word idx>": "text"}}, see core/captions.py.
    caption_overrides: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    thumbnail_time_s: Mapped[float | None] = mapped_column(Float)  # clip-relative

    render_status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    progress: Mapped[float | None] = mapped_column(Float)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    rq_job_id: Mapped[str | None] = mapped_column(String(200))
    error: Mapped[str | None] = mapped_column(Text)  # reason + next step (NFR-U2)

    # Relative to settings.media_dir. Set only when the file is complete (NFR-R1).
    output_path: Mapped[str | None] = mapped_column(Text)
    thumbnail_path: Mapped[str | None] = mapped_column(Text)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    fps: Mapped[float | None] = mapped_column(Float)
    duration_s: Mapped[float | None] = mapped_column(Float)
    # [{"kind": "platform" | "length" | "layout" | "reframe", "message": str, ...}]
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    render_seconds: Mapped[float | None] = mapped_column(Float)

    # Campaign data (FR-CMP-07, FR-CMP-09, FR-CMP-10). All null for videos without a campaign.
    # {"path", "filename", "origin", "position", "width_pct", "opacity", "margin_px"}: the
    # watermark this version was rendered with, or null when it has none.
    watermark: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # {"evaluated_at", "passed", "results": [{"rule", "label", "ok", "reason"}]}
    rule_results: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    manual_checks: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # {check id: bool}
    # Why the owner kept the clip although a check failed; stays on the version for the Log.
    rules_override_reason: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    clip: Mapped[Clip] = relationship(back_populates="versions")
