"""signals and corroborating facts

Revision ID: 0006_signals
Revises: 0005_companies_research
"""

import sqlalchemy as sa
from alembic import op

revision = "0006_signals"
down_revision = "0005_companies_research"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "signals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "company_id",
            sa.Integer(),
            sa.ForeignKey("companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "fact_id",
            sa.Integer(),
            sa.ForeignKey("facts.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("type", sa.String(50), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
    )
    op.create_index("ix_signals_company_id", "signals", ["company_id"])
    op.create_table(
        "signal_corroborations",
        sa.Column(
            "signal_id",
            sa.Integer(),
            sa.ForeignKey("signals.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "fact_id",
            sa.Integer(),
            sa.ForeignKey("facts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )


def downgrade() -> None:
    op.drop_table("signal_corroborations")
    op.drop_table("signals")
