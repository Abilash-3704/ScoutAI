"""draft versions: each drafts row is one version; draft_id groups the versions of one Draft

Revision ID: 0013_draft_versions
Revises: 0012_drafts
"""

import sqlalchemy as sa
from alembic import op

revision = "0013_draft_versions"
down_revision = "0012_drafts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("drafts", sa.Column("draft_id", sa.Integer(), nullable=True))
    op.add_column("drafts", sa.Column("tone", sa.String(20), nullable=True))
    op.add_column(
        "drafts", sa.Column("origin", sa.String(20), nullable=False, server_default="generated")
    )
    op.execute("UPDATE drafts SET draft_id = id")
    op.alter_column("drafts", "draft_id", nullable=False)
    op.create_index("ix_drafts_draft_id", "drafts", ["draft_id"])


def downgrade() -> None:
    op.drop_index("ix_drafts_draft_id", "drafts")
    op.drop_column("drafts", "origin")
    op.drop_column("drafts", "tone")
    op.drop_column("drafts", "draft_id")
