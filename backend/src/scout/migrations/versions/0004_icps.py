"""icps

Revision ID: 0004_icps
Revises: 0003_seller_profile
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004_icps"
down_revision = "0003_seller_profile"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "icps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("filters", JSONB(), nullable=False),
        sa.Column("fit_weight", sa.Integer(), nullable=False),
        sa.Column("timing_weight", sa.Integer(), nullable=False),
        sa.Column("prompt_version", sa.String(100), nullable=False),
        sa.Column("parse_model", sa.String(100), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_icps_user_id", "icps", ["user_id"])


def downgrade() -> None:
    op.drop_table("icps")
