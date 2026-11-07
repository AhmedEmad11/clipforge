"""sources.language becomes the owner's choice: NOT NULL, default 'en', en|ar only

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Earlier rows hold Whisper's detected code (or NULL); the language is now chosen, so every
    # existing source is treated as English unless it was detected as Arabic.
    op.execute("UPDATE sources SET language = 'ar' WHERE lower(language) = 'ar'")
    op.execute("UPDATE sources SET language = 'en' WHERE language IS NULL OR language <> 'ar'")
    op.alter_column(
        "sources",
        "language",
        existing_type=sa.String(16),
        nullable=False,
        server_default="en",
    )
    op.create_check_constraint("ck_sources_language", "sources", "language IN ('en', 'ar')")


def downgrade() -> None:
    op.drop_constraint("ck_sources_language", "sources", type_="check")
    op.alter_column(
        "sources", "language", existing_type=sa.String(16), nullable=True, server_default=None
    )
