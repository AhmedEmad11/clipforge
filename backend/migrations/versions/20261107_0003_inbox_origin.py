"""allow origin 'inbox' on sources

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-07
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_sources_origin", "sources", type_="check")
    op.create_check_constraint(
        "ck_sources_origin", "sources", "origin IN ('upload', 'url', 'inbox')"
    )


def downgrade() -> None:
    # Inbox sources have no equivalent in the old constraint; treat them as uploads.
    op.execute("UPDATE sources SET origin = 'upload' WHERE origin = 'inbox'")
    op.drop_constraint("ck_sources_origin", "sources", type_="check")
    op.create_check_constraint("ck_sources_origin", "sources", "origin IN ('upload', 'url')")
