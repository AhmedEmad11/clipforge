import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow


class Candidate(Base):
    """One proposed clip. Every proposal is kept (dropped ones too, with a reason) so the owner
    can see why something is missing; merge sets `kept` and `rank` (FR-HLT-05..07)."""

    __tablename__ = "candidates"
    __table_args__ = (
        CheckConstraint(
            "origin IN ('gemma', 'claude_import', 'manual')", name="ck_candidates_origin"
        ),
        Index("ix_candidates_source_origin", "source_id", "origin"),
        Index("ix_candidates_source_rank", "source_id", "kept", "rank"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False
    )
    origin: Mapped[str] = mapped_column(String(16), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(50), nullable=False)
    # Snapped word range and times. Proposals dropped before snapping (`eligible` false) keep
    # the clamped proposal here for debugging, with times of that raw range (0 if unknown).
    start_word_idx: Mapped[int] = mapped_column(Integer, nullable=False)
    end_word_idx: Mapped[int] = mapped_column(Integer, nullable=False)
    start_s: Mapped[float] = mapped_column(Float, nullable=False)
    end_s: Mapped[float] = mapped_column(Float, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    hook: Mapped[str] = mapped_column(String(400), nullable=False)
    reason: Mapped[str] = mapped_column(String(600), nullable=False)
    hook_strength: Mapped[int] = mapped_column(Integer, nullable=False)
    self_contained: Mapped[int] = mapped_column(Integer, nullable=False)
    payoff: Mapped[int] = mapped_column(Integer, nullable=False)
    surprise: Mapped[int] = mapped_column(Integer, nullable=False)
    llm_score: Mapped[float] = mapped_column(Float, nullable=False)
    loudness_score: Mapped[float] = mapped_column(Float, nullable=False)
    speech_rate_score: Mapped[float] = mapped_column(Float, nullable=False)
    # Score before the agreement bonus: merge always restarts from it, so re-merging is stable.
    base_score: Mapped[float] = mapped_column(Float, nullable=False)
    agreement_bonus: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    # False when the proposal was rejected while snapping (bad indices, cannot fit the length
    # range): merge ignores such rows and never changes their dropped_reason.
    eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    kept: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rank: Mapped[int | None] = mapped_column(Integer)
    dropped_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
