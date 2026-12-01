"""integrations: a user's connection to an outside service, with encrypted tokens

Revision ID: 0022_integrations
Revises: 0021_seen_signal_digest_keys
"""

import sqlalchemy as sa
from alembic import op

revision = "0022_integrations"
down_revision = "0021_seen_signal_digest_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "integrations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(30), nullable=False),
        sa.Column("encrypted_tokens", sa.Text(), nullable=False),
        sa.Column("account", sa.String(255), nullable=False),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "provider", name="uq_integrations_user_provider"),
    )


def downgrade() -> None:
    op.drop_table("integrations")
