"""sequence membership and step day on drafts

Revision ID: 0015_sequences
Revises: 0014_approval_audit
"""

import sqlalchemy as sa
from alembic import op

revision = "0015_sequences"
down_revision = "0014_approval_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("drafts", sa.Column("sequence_id", sa.Integer(), nullable=True))
    op.add_column("drafts", sa.Column("step_day", sa.Integer(), nullable=True))
    op.create_index("ix_drafts_sequence_id", "drafts", ["sequence_id"])


def downgrade() -> None:
    op.drop_index("ix_drafts_sequence_id", table_name="drafts")
    op.drop_column("drafts", "step_day")
    op.drop_column("drafts", "sequence_id")
