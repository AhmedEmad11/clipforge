"""candidates: highlight proposals from every origin (FR-HLT-05..07)

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-08
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "candidates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("prompt_version", sa.String(50), nullable=False),
        sa.Column("start_word_idx", sa.Integer, nullable=False),
        sa.Column("end_word_idx", sa.Integer, nullable=False),
        sa.Column("start_s", sa.Float, nullable=False),
        sa.Column("end_s", sa.Float, nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("hook", sa.String(400), nullable=False),
        sa.Column("reason", sa.String(600), nullable=False),
        sa.Column("hook_strength", sa.Integer, nullable=False),
        sa.Column("self_contained", sa.Integer, nullable=False),
        sa.Column("payoff", sa.Integer, nullable=False),
        sa.Column("surprise", sa.Integer, nullable=False),
        sa.Column("llm_score", sa.Float, nullable=False),
        sa.Column("loudness_score", sa.Float, nullable=False),
        sa.Column("speech_rate_score", sa.Float, nullable=False),
        sa.Column("base_score", sa.Float, nullable=False),
        sa.Column("agreement_bonus", sa.Float, nullable=False, server_default="0"),
        sa.Column("score", sa.Float, nullable=False),
        sa.Column("eligible", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("kept", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("rank", sa.Integer),
        sa.Column("dropped_reason", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "origin IN ('gemma', 'claude_import', 'manual')", name="ck_candidates_origin"
        ),
    )
    op.create_index("ix_candidates_source_origin", "candidates", ["source_id", "origin"])
    op.create_index("ix_candidates_source_rank", "candidates", ["source_id", "kept", "rank"])


def downgrade() -> None:
    op.drop_index("ix_candidates_source_rank", table_name="candidates")
    op.drop_index("ix_candidates_source_origin", table_name="candidates")
    op.drop_table("candidates")
