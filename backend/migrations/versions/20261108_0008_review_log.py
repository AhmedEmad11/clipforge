"""review and log: clip review fields, post links, hook alternatives, queue indexes
(FR-REV-01/02/05/07/09, FR-LOG-02/03, NFR-P3)

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-08
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("clips", sa.Column("reject_reason", sa.Text))
    op.add_column("clips", sa.Column("origin", sa.String(16), nullable=False, server_default="detected"))
    op.add_column("clips", sa.Column("title", sa.String(200)))
    op.add_column("clips", sa.Column("output_path", sa.Text))
    op.create_check_constraint("ck_clips_origin", "clips", "origin IN ('detected', 'manual')")
    op.create_index("ix_clips_status", "clips", ["status"])
    op.create_index("ix_clips_source_status", "clips", ["source_id", "status"])
    op.create_index(
        "ix_clip_versions_clip_status", "clip_versions", ["clip_id", "render_status", "version"]
    )

    op.create_table(
        "post_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "clip_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("clips.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("platform", sa.String(24), nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "platform IN ('tiktok', 'youtube_shorts', 'instagram_reels', 'other')",
            name="ck_post_links_platform",
        ),
    )
    op.create_index("ix_post_links_clip", "post_links", ["clip_id"])

    op.create_table(
        "hook_alternative_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "clip_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("clips.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("hooks", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("model", sa.String(100)),
        sa.Column("prompt_version", sa.String(50)),
        sa.Column("error", sa.Text),
        sa.Column("rq_job_id", sa.String(200)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed')", name="ck_hook_runs_status"
        ),
    )
    op.create_index("ix_hook_runs_clip", "hook_alternative_runs", ["clip_id", "created_at"])


def downgrade() -> None:
    op.drop_table("hook_alternative_runs")
    op.drop_table("post_links")
    op.drop_index("ix_clip_versions_clip_status", "clip_versions")
    op.drop_index("ix_clips_source_status", "clips")
    op.drop_index("ix_clips_status", "clips")
    op.drop_constraint("ck_clips_origin", "clips")
    for col in ("output_path", "title", "origin", "reject_reason"):
        op.drop_column("clips", col)
