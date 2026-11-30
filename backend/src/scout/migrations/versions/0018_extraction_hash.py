"""companies.extraction_hash: skip LLM extraction when pages are unchanged

Revision ID: 0018_extraction_hash
Revises: 0017_evaluation
"""

import sqlalchemy as sa
from alembic import op

revision = "0018_extraction_hash"
down_revision = "0017_evaluation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("extraction_hash", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("companies", "extraction_hash")
