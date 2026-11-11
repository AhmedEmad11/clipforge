import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.campaigns import (
    CAMPAIGN_NAME_MAX_LENGTH,
    DEFAULT_WATERMARK_MARGIN_PX,
    DEFAULT_WATERMARK_OPACITY,
    DEFAULT_WATERMARK_POSITION,
    DEFAULT_WATERMARK_WIDTH_PCT,
)
from app.models.base import Base, TimestampMixin, utcnow


class Campaign(TimestampMixin, Base):
    """A brief the owner clips for: rules, a checklist and one watermark (FR-CMP-01..05)."""

    __tablename__ = "campaigns"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'ended')", name="ck_campaigns_status"),
        CheckConstraint("char_length(btrim(name)) > 0", name="ck_campaigns_name_nonblank"),
        # Names are unique ignoring case ("Summer Cup" and "summer cup" are one campaign).
        Index("uq_campaigns_name_ci", text("lower(name)"), unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(CAMPAIGN_NAME_MAX_LENGTH), nullable=False)
    link: Mapped[str | None] = mapped_column(Text)  # stored and shown, never fetched
    deadline: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    notes: Mapped[str | None] = mapped_column(Text)
    rules_text: Mapped[str | None] = mapped_column(Text)
    # See app.core.campaign_rules: {} means no rules to check.
    checklist: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # Watermark image, relative to settings.media_dir ("campaigns/<id>/watermark.png").
    watermark_path: Mapped[str | None] = mapped_column(Text)
    watermark_filename: Mapped[str | None] = mapped_column(Text)
    watermark_position: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DEFAULT_WATERMARK_POSITION
    )
    watermark_width_pct: Mapped[float] = mapped_column(
        Float, nullable=False, default=DEFAULT_WATERMARK_WIDTH_PCT
    )
    watermark_opacity: Mapped[float] = mapped_column(
        Float, nullable=False, default=DEFAULT_WATERMARK_OPACITY
    )
    watermark_margin_px: Mapped[int] = mapped_column(
        Integer, nullable=False, default=DEFAULT_WATERMARK_MARGIN_PX
    )

    files: Mapped[list["CampaignFile"]] = relationship(
        back_populates="campaign",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="CampaignFile.created_at",
    )


class CampaignFile(Base):
    """A rules file attached to a campaign (FR-CMP-02)."""

    __tablename__ = "campaign_files"
    __table_args__ = (Index("ix_campaign_files_campaign", "campaign_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Relative to settings.media_dir: "campaigns/<campaign>/files/<file id><ext>".
    path: Mapped[str] = mapped_column(Text, nullable=False)
    extracted_text: Mapped[str | None] = mapped_column(Text)  # TXT and MD only (FR-CMP-02)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    campaign: Mapped[Campaign] = relationship(back_populates="files")
