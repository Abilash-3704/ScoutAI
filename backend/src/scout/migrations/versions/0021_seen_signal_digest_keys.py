"""seen_signals.key becomes a sha256 digest, so it can never outgrow its unique index

A key used to embed the Signal's summary (unbounded). Every existing key is replaced by the digest
of the same text, which is exactly what `signal_key` now returns for the same Signal: Signals a
user has already seen stay seen and nothing re-alerts after the upgrade.

Revision ID: 0021_seen_signal_digest_keys
Revises: 0020_watchlists
"""

import sqlalchemy as sa
from alembic import op

revision = "0021_seen_signal_digest_keys"
down_revision = "0020_watchlists"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Rows are rewritten in place; the unique index only needs the new values to stay distinct,
    # which a hash of distinct keys is.
    op.execute(
        "UPDATE seen_signals SET key = encode(sha256(convert_to(key, 'UTF8')), 'hex') "
        "WHERE length(key) <> 64 OR key !~ '^[0-9a-f]{64}$'"
    )
    op.alter_column("seen_signals", "key", type_=sa.String(64), existing_nullable=False)


def downgrade() -> None:
    # Digests cannot be turned back into the old keys; they stay valid as (unmatched) keys.
    op.alter_column("seen_signals", "key", type_=sa.String(2500), existing_nullable=False)
