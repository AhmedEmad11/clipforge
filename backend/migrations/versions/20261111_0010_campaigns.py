"""campaigns, campaign files, source campaign link and watermark, version rule checks

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-11
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "campaigns",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("link", sa.Text),
        sa.Column("deadline", sa.Date),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("notes", sa.Text),
        sa.Column("rules_text", sa.Text),
        sa.Column(
            "checklist",
            postgresql.JSONB,
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("watermark_path", sa.Text),
        sa.Column("watermark_filename", sa.Text),
        sa.Column("watermark_position", sa.String(16), nullable=False, server_default="bottom_right"),
        sa.Column("watermark_width_pct", sa.Float, nullable=False, server_default="20"),
        sa.Column("watermark_opacity", sa.Float, nullable=False, server_default="0.85"),
        sa.Column("watermark_margin_px", sa.Integer, nullable=False, server_default="40"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('active', 'ended')", name="ck_campaigns_status"),
        sa.CheckConstraint("char_length(btrim(name)) > 0", name="ck_campaigns_name_nonblank"),
    )
    op.create_index("uq_campaigns_name_ci", "campaigns", [sa.text("lower(name)")], unique=True)

    op.create_table(
        "campaign_files",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "campaign_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("filename", sa.Text, nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("path", sa.Text, nullable=False),
        sa.Column("extracted_text", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_campaign_files_campaign", "campaign_files", ["campaign_id"])

    op.add_column(
        "sources",
        sa.Column(
            "campaign_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("campaigns.id", ondelete="RESTRICT"),
        ),
    )
    op.create_index("ix_sources_campaign_id", "sources", ["campaign_id"])
    op.add_column(
        "sources",
        sa.Column("watermark_mode", sa.String(16), nullable=False, server_default="campaign"),
    )
    op.add_column("sources", sa.Column("custom_watermark_path", sa.Text))
    op.add_column("sources", sa.Column("custom_watermark_filename", sa.Text))
    op.add_column("sources", sa.Column("custom_watermark_settings", postgresql.JSONB))
    op.create_check_constraint(
        "ck_sources_watermark_mode",
        "sources",
        "watermark_mode IN ('campaign', 'custom', 'none')",
    )

    op.add_column("clip_versions", sa.Column("watermark", postgresql.JSONB))
    op.add_column("clip_versions", sa.Column("rule_results", postgresql.JSONB))
    op.add_column("clip_versions", sa.Column("manual_checks", postgresql.JSONB))
    op.add_column("clip_versions", sa.Column("rules_override_reason", sa.Text))


def downgrade() -> None:
    for column in ("rules_override_reason", "manual_checks", "rule_results", "watermark"):
        op.drop_column("clip_versions", column)
    op.drop_constraint("ck_sources_watermark_mode", "sources", type_="check")
    for column in (
        "custom_watermark_settings",
        "custom_watermark_filename",
        "custom_watermark_path",
        "watermark_mode",
    ):
        op.drop_column("sources", column)
    op.drop_index("ix_sources_campaign_id", table_name="sources")
    op.drop_column("sources", "campaign_id")
    op.drop_index("ix_campaign_files_campaign", table_name="campaign_files")
    op.drop_table("campaign_files")
    op.drop_index("uq_campaigns_name_ci", table_name="campaigns")
    op.drop_table("campaigns")
