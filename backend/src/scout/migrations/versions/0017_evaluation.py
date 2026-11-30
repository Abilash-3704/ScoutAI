"""eval runs and Fact reports

Revision ID: 0017_evaluation
Revises: 0016_review_fixes
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0017_evaluation"
down_revision = "0016_review_fixes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "eval_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("prompt_version", sa.String(100), nullable=False),
        sa.Column("companies", sa.Integer(), nullable=False),
        sa.Column("fact_precision", sa.Float(), nullable=True),
        sa.Column("hallucination_rate", sa.Float(), nullable=True),
        sa.Column("freshness_accuracy", sa.Float(), nullable=True),
        sa.Column("claim_check_pass_rate", sa.Float(), nullable=True),
        sa.Column("details", postgresql.JSONB(), nullable=False),
    )
    # The Fact is copied into the report: re-researching a Company replaces its Facts, and the
    # report must outlive that (fact_id is then set to NULL).
    op.create_table(
        "fact_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("fact_id", sa.Integer(), sa.ForeignKey("facts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(50), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("source_url", sa.String(2000), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "fact_id", name="uq_fact_reports_user_fact"),
    )


def downgrade() -> None:
    op.drop_table("fact_reports")
    op.drop_table("eval_runs")
