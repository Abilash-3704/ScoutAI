"""match scores

Revision ID: 0010_match_scores
Revises: 0009_accounts_exclusions
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010_match_scores"
down_revision = "0009_accounts_exclusions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("matches", sa.Column("fit_score", sa.Integer(), nullable=True))
    op.add_column("matches", sa.Column("timing_score", sa.Integer(), nullable=True))
    op.add_column("matches", sa.Column("score", sa.Integer(), nullable=True))
    op.add_column("matches", sa.Column("explanation", sa.Text(), nullable=True))
    op.add_column("matches", sa.Column("breakdown", JSONB(), nullable=True))


def downgrade() -> None:
    for column in ("breakdown", "explanation", "score", "timing_score", "fit_score"):
        op.drop_column("matches", column)
