"""create sources and stage_runs

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-07
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("url", sa.Text()),
        sa.Column("original_filename", sa.Text()),
        sa.Column("file_path", sa.Text()),
        sa.Column("size_bytes", sa.BigInteger()),
        sa.Column("permission_type", sa.String(40), nullable=False),
        sa.Column("permission_note", sa.String(500), nullable=False),
        sa.Column("duration_s", sa.Float()),
        sa.Column("width", sa.Integer()),
        sa.Column("height", sa.Integer()),
        sa.Column("fps", sa.Float()),
        sa.Column("video_codec", sa.String(64)),
        sa.Column("audio_codec", sa.String(64)),
        sa.Column("language", sa.String(16)),
        sa.Column("status", sa.String(16), nullable=False),
        *_timestamps(),
        sa.CheckConstraint("origin IN ('upload', 'url')", name="ck_sources_origin"),
        sa.CheckConstraint(
            "permission_type IN ('own_content', 'campaign_or_creator_permission', 'other')",
            name="ck_sources_permission_type",
        ),
        sa.CheckConstraint("char_length(btrim(permission_note)) > 0", name="ck_sources_note_nonblank"),
        sa.CheckConstraint(
            "status IN ('uploading', 'downloading', 'processing', 'ready', 'failed')",
            name="ck_sources_status",
        ),
    )
    op.create_table(
        "stage_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("progress", sa.Float()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.Text()),
        sa.Column("output_ref", sa.JSON()),
        sa.Column("rq_job_id", sa.String(200)),
        *_timestamps(),
        sa.UniqueConstraint("source_id", "stage", name="uq_stage_runs_source_stage"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed')", name="ck_stage_runs_status"
        ),
    )
    op.create_index("ix_stage_runs_source_id", "stage_runs", ["source_id"])


def downgrade() -> None:
    op.drop_index("ix_stage_runs_source_id", table_name="stage_runs")
    op.drop_table("stage_runs")
    op.drop_table("sources")
