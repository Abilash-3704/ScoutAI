"""seller profile

Revision ID: 0003_seller_profile
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_seller_profile"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "seller_profiles",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("what_you_sell", sa.Text(), nullable=False, server_default=""),
        sa.Column("who_it_helps", sa.Text(), nullable=False, server_default=""),
        sa.Column("key_benefits", sa.Text(), nullable=False, server_default=""),
        sa.Column("proof_points", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("seller_profiles")
