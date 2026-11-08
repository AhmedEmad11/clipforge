"""clips and clip versions: rendered vertical clips (FR-RND-01, FR-RND-09)

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-08
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "clips",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "candidate_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("candidates.id", ondelete="SET NULL"),
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="to_review"),
        sa.Column("notes", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('to_review', 'kept', 'rejected', 'posted')", name="ck_clips_status"
        ),
    )
    op.create_index("ix_clips_source", "clips", ["source_id"])
    op.create_index("ix_clips_candidate", "clips", ["candidate_id"])
    op.create_table(
        "clip_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "clip_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("clips.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("start_s", sa.Float, nullable=False),
        sa.Column("end_s", sa.Float, nullable=False),
        sa.Column("layout", sa.String(16), nullable=False),
        sa.Column("caption_style", sa.String(32), nullable=False),
        sa.Column("hook_text", sa.Text),
        sa.Column("caption_overrides", postgresql.JSONB),
        sa.Column("thumbnail_time_s", sa.Float),
        sa.Column("render_status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("progress", sa.Float),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer, nullable=False, server_default="2"),
        sa.Column("rq_job_id", sa.String(200)),
        sa.Column("error", sa.Text),
        sa.Column("output_path", sa.Text),
        sa.Column("thumbnail_path", sa.Text),
        sa.Column("width", sa.Integer),
        sa.Column("height", sa.Integer),
        sa.Column("fps", sa.Float),
        sa.Column("duration_s", sa.Float),
        sa.Column("warnings", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("render_seconds", sa.Float),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("clip_id", "version", name="uq_clip_versions_clip_version"),
        sa.CheckConstraint(
            "layout IN ('auto_crop', 'fit_blur', 'split')", name="ck_clip_versions_layout"
        ),
        sa.CheckConstraint(
            "render_status IN ('queued', 'running', 'done', 'failed')",
            name="ck_clip_versions_render_status",
        ),
        sa.CheckConstraint("end_s > start_s", name="ck_clip_versions_range"),
    )
    op.create_index("ix_clip_versions_status", "clip_versions", ["render_status"])


def downgrade() -> None:
    op.drop_table("clip_versions")
    op.drop_table("clips")
