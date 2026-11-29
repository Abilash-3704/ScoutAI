"""search filters

Revision ID: 0011_search_filters
Revises: 0010_match_scores
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0011_search_filters"
down_revision = "0010_match_scores"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("searches", sa.Column("filters", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("searches", "filters")
