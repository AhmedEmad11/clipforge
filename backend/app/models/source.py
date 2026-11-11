import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import BigInteger, CheckConstraint, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import PERMISSION_NOTE_MAX_LENGTH
from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.stage_run import StageRun


class Source(TimestampMixin, Base):
    __tablename__ = "sources"
    __table_args__ = (
        CheckConstraint("origin IN ('upload', 'url', 'inbox')", name="ck_sources_origin"),
        CheckConstraint(
            "permission_type IN ('own_content', 'campaign_or_creator_permission', 'other')",
            name="ck_sources_permission_type",
        ),
        CheckConstraint("char_length(btrim(permission_note)) > 0", name="ck_sources_note_nonblank"),
        CheckConstraint("language IN ('en', 'ar')", name="ck_sources_language"),
        CheckConstraint(
            "watermark_mode IN ('campaign', 'custom', 'none')", name="ck_sources_watermark_mode"
        ),
        CheckConstraint(
            "status IN ('uploading', 'downloading', 'processing', 'ready', 'failed')",
            name="ck_sources_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    origin: Mapped[str] = mapped_column(String(16), nullable=False)
    url: Mapped[str | None] = mapped_column(Text)
    original_filename: Mapped[str | None] = mapped_column(Text)
    # Relative to settings.media_dir, e.g. "sources/<id>/original.mp4"; None until media exists.
    file_path: Mapped[str | None] = mapped_column(Text)
    # Expected total while an upload is in progress, actual file size afterwards.
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    permission_type: Mapped[str] = mapped_column(String(40), nullable=False)
    permission_note: Mapped[str] = mapped_column(String(PERMISSION_NOTE_MAX_LENGTH), nullable=False)
    duration_s: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    fps: Mapped[float | None] = mapped_column(Float)
    video_codec: Mapped[str | None] = mapped_column(String(64))
    audio_codec: Mapped[str | None] = mapped_column(String(64))
    # Spoken language, chosen by the owner (never auto-detected, FR-TRN-06): "en" or "ar".
    language: Mapped[str] = mapped_column(String(16), nullable=False, server_default="en")
    # e.g. "large-v3-turbo (cuda)": what actually produced the transcript.
    transcript_model: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(16), nullable=False)

    # Optional campaign (FR-CMP-04). RESTRICT: a campaign with videos is set to ended, not deleted.
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="RESTRICT"), index=True
    )
    # Which watermark the clips get (FR-CMP-06): the campaign's, this video's own, or none.
    watermark_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="campaign", server_default="campaign"
    )
    # Relative to settings.media_dir ("sources/<id>/watermark.png"), used when mode is custom.
    custom_watermark_path: Mapped[str | None] = mapped_column(Text)
    custom_watermark_filename: Mapped[str | None] = mapped_column(Text)
    # {"position", "width_pct", "opacity", "margin_px"}; missing keys use the defaults.
    custom_watermark_settings: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    stage_runs: Mapped[list["StageRun"]] = relationship(
        back_populates="source", cascade="all, delete-orphan", passive_deletes=True
    )
