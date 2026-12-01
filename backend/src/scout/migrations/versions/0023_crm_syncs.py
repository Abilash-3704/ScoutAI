"""crm_syncs: one row per approved Draft version sent to a connected CRM

Revision ID: 0023_crm_syncs
Revises: 0022_integrations
"""

import sqlalchemy as sa
from alembic import op

revision = "0023_crm_syncs"
down_revision = "0022_integrations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "crm_syncs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("draft_pk", sa.Integer(), sa.ForeignKey("drafts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("crm_company_id", sa.String(100), nullable=True),
        sa.Column("crm_note_id", sa.String(100), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "provider", "draft_pk", name="uq_crm_syncs_draft"),
    )


def downgrade() -> None:
    op.drop_table("crm_syncs")
