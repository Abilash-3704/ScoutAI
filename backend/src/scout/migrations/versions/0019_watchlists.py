"""watchlists, watchlist_items, seen_signals, signal_alerts, scheduler_runs

Revision ID: 0019_watchlists
Revises: 0018_extraction_hash
"""

import sqlalchemy as sa
from alembic import op

revision = "0019_watchlists"
down_revision = "0018_extraction_hash"
branch_labels = None
depends_on = None

_NOW = sa.text("now()")


def _fk(table: str) -> sa.ForeignKey:
    return sa.ForeignKey(f"{table}.id", ondelete="CASCADE")


def upgrade() -> None:
    op.create_table(
        "watchlists",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), _fk("users"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.UniqueConstraint("user_id", "name", name="uq_watchlists_user_name"),
    )
    op.create_table(
        "watchlist_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("watchlist_id", sa.Integer(), _fk("watchlists"), nullable=False),
        sa.Column("company_id", sa.Integer(), _fk("companies"), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("watchlist_id", "company_id", name="uq_watchlist_items"),
    )
    op.create_table(
        "seen_signals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), _fk("users"), nullable=False),
        sa.Column("company_id", sa.Integer(), _fk("companies"), nullable=False),
        sa.Column("key", sa.String(2500), nullable=False),
        sa.UniqueConstraint("user_id", "company_id", "key", name="uq_seen_signals"),
    )
    op.create_table(
        "signal_alerts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), _fk("users"), nullable=False),
        sa.Column("company_id", sa.Integer(), _fk("companies"), nullable=False),
        sa.Column("type", sa.String(50), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("source_url", sa.String(2000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("digested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_signal_alerts_user_id", "signal_alerts", ["user_id"])
    op.create_table(
        "scheduler_runs",
        sa.Column("name", sa.String(100), primary_key=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("scheduler_runs")
    op.drop_index("ix_signal_alerts_user_id", table_name="signal_alerts")
    op.drop_table("signal_alerts")
    op.drop_table("seen_signals")
    op.drop_table("watchlist_items")
    op.drop_table("watchlists")
